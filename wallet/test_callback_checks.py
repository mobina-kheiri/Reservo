from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from unittest.mock import patch

import pytest
from django.db import close_old_connections

from wallet.callback_checks import (
    CallbackDecision,
    VerifiedPayment,
    check_callback,
    handle_failed_callback,
    handle_successful_callback,
    process_provider_callback,
)
from wallet.models import TopUp, Wallet, WalletTransaction
from wallet.provider_registry import UnsupportedProviderError

pytestmark = pytest.mark.django_db


class FakeVerifier:
    def __init__(self, payment=None, error=None):
        self.payment = payment
        self.error = error

    def verify(self, message):
        if self.error:
            raise self.error
        return self.payment


@pytest.fixture
def top_up(customer):
    return TopUp.objects.create(
        wallet=customer.wallet,
        amount=100,
        provider="simulated",
        provider_reference="123",
    )


@pytest.fixture
def payment():
    return VerifiedPayment(
        provider="simulated", reference="123", amount_toman=100, status="succeeded"
    )


def test_unverified_message_stops_before_reading_top_up():
    with pytest.raises(ValueError, match="unverified"):
        check_callback({}, FakeVerifier(error=ValueError("unverified")))


@pytest.mark.parametrize("status", ["pending", "succeeded", "failed"])
def test_matching_verified_details_do_not_change_data(top_up, payment, status):
    assert (
        check_callback({}, FakeVerifier(replace(payment, status=status)))
        == CallbackDecision.MATCHED
    )
    top_up.refresh_from_db()
    assert top_up.status == "pending"
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"amount_toman": 80},
        {"amount_toman": 100.0},
        {"amount_toman": True},
        {"status": "unknown"},
    ],
)
def test_mismatched_or_invalid_verified_details_need_review(top_up, payment, changes):
    assert (
        check_callback({}, FakeVerifier(replace(payment, **changes)))
        == CallbackDecision.REVIEW
    )
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0


def test_missing_saved_reference_needs_retry(top_up, payment):
    TopUp.objects.filter(pk=top_up.pk).update(provider_reference=None)
    assert check_callback({}, FakeVerifier(payment)) == CallbackDecision.RETRY
    assert not WalletTransaction.objects.exists()


@pytest.mark.parametrize("changes", [{"provider": "other"}, {"reference": "456"}])
def test_unknown_provider_or_reference_needs_retry(top_up, payment, changes):
    assert (
        check_callback({}, FakeVerifier(replace(payment, **changes)))
        == CallbackDecision.RETRY
    )
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0


def test_verified_failure_and_retry_do_not_credit(top_up, payment):
    verifier = FakeVerifier(replace(payment, status="failed"))
    assert handle_failed_callback({}, verifier) == CallbackDecision.MATCHED
    assert handle_failed_callback({}, verifier) == CallbackDecision.MATCHED
    top_up.refresh_from_db()
    assert top_up.status == "failed"
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()


def test_conflicting_failure_on_completed_top_up_needs_review(top_up, payment):
    entry = WalletTransaction.objects.create(
        wallet=top_up.wallet, type="top_up", amount=100, balance_after=100
    )
    TopUp.objects.filter(pk=top_up.pk).update(
        status="completed", wallet_transaction=entry
    )
    assert (
        handle_failed_callback({}, FakeVerifier(replace(payment, status="failed")))
        == CallbackDecision.REVIEW
    )
    top_up.refresh_from_db()
    assert top_up.status == "completed"
    assert top_up.wallet_transaction_id == entry.pk


def test_failure_unverified_or_mismatched_leaves_pending(top_up, payment):
    with pytest.raises(ValueError):
        handle_failed_callback({}, FakeVerifier(error=ValueError("unverified")))
    assert (
        handle_failed_callback(
            {}, FakeVerifier(replace(payment, status="failed", amount_toman=80))
        )
        == CallbackDecision.REVIEW
    )
    assert (
        handle_failed_callback(
            {}, FakeVerifier(replace(payment, status="failed", reference="unknown"))
        )
        == CallbackDecision.RETRY
    )
    top_up.refresh_from_db()
    assert top_up.status == "pending"
    assert not WalletTransaction.objects.exists()


def test_success_does_not_get_treated_as_failure(top_up, payment):
    assert handle_failed_callback({}, FakeVerifier(payment)) == CallbackDecision.REVIEW
    top_up.refresh_from_db()
    assert top_up.status == "pending"


def test_non_exact_verified_amount_is_preserved_but_cannot_credit(top_up, payment):
    verified = replace(
        payment,
        event_id="event-1",
        original_amount="100.5",
        original_unit="toman",
        amount_toman=None,
    )
    assert verified.event_id == "event-1"
    assert verified.original_amount == "100.5"
    assert verified.original_unit == "toman"
    assert (
        handle_successful_callback({}, FakeVerifier(verified))
        == CallbackDecision.REVIEW
    )
    top_up.refresh_from_db()
    assert top_up.status == "pending"
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_failed_callbacks_leave_one_failed_top_up(top_up, payment):
    top_up_id = top_up.pk
    wallet_id = top_up.wallet_id
    failed = replace(payment, status="failed")
    barrier = Barrier(2)

    def run():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return handle_failed_callback({}, FakeVerifier(failed))
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert results == [CallbackDecision.MATCHED, CallbackDecision.MATCHED]
    assert TopUp.objects.get(pk=top_up_id).status == "failed"
    assert Wallet.objects.get(pk=wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()


def test_success_and_retry_credit_only_once(top_up, payment):
    verifier = FakeVerifier(payment)
    assert handle_successful_callback({}, verifier) == CallbackDecision.MATCHED
    assert handle_successful_callback({}, verifier) == CallbackDecision.MATCHED
    top_up.refresh_from_db()
    assert top_up.status == "completed"
    assert top_up.wallet_transaction.amount == 100
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 100
    assert WalletTransaction.objects.count() == 1


def test_success_rolls_back_if_top_up_save_fails(top_up, payment):
    with (
        patch.object(TopUp, "save", side_effect=RuntimeError("failed")),
        pytest.raises(RuntimeError),
    ):
        handle_successful_callback({}, FakeVerifier(payment))
    top_up.refresh_from_db()
    assert top_up.status == "pending"
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()


def test_success_for_failed_top_up_needs_review(top_up, payment):
    TopUp.objects.filter(pk=top_up.pk).update(status="failed")
    assert (
        handle_successful_callback({}, FakeVerifier(payment)) == CallbackDecision.REVIEW
    )
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_simultaneous_success_callbacks_credit_once(top_up, payment):
    wallet_id = top_up.wallet_id
    barrier = Barrier(2)

    def run():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return handle_successful_callback({}, FakeVerifier(payment))
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert results == [CallbackDecision.MATCHED, CallbackDecision.MATCHED]
    assert Wallet.objects.get(pk=wallet_id).balance == 100
    assert WalletTransaction.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_simultaneous_success_and_failure_report_conflict(top_up, payment):
    top_up_id, wallet_id = top_up.pk, top_up.wallet_id
    barrier = Barrier(2)

    def run(status):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            verifier = FakeVerifier(replace(payment, status=status))
            if status == "succeeded":
                return handle_successful_callback({}, verifier)
            return handle_failed_callback({}, verifier)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        success, failure = list(pool.map(run, ["succeeded", "failed"]))
    saved = TopUp.objects.get(pk=top_up_id)
    balance = Wallet.objects.get(pk=wallet_id).balance
    if saved.status == "completed":
        assert (success, failure) == (CallbackDecision.MATCHED, CallbackDecision.REVIEW)
        assert balance == 100
        assert WalletTransaction.objects.count() == 1
    else:
        assert saved.status == "failed"
        assert (success, failure) == (CallbackDecision.REVIEW, CallbackDecision.MATCHED)
        assert balance == 0
        assert not WalletTransaction.objects.exists()


def test_entry_rejects_unknown_provider_before_credit(top_up):
    with pytest.raises(UnsupportedProviderError):
        process_provider_callback("simulated", {})
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0


def test_entry_rejects_mismatched_verified_provider(top_up, payment, monkeypatch):
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS", {"other": FakeVerifier(payment)}
    )
    assert process_provider_callback("other", {}) == CallbackDecision.REVIEW
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()


def test_entry_verifies_once_and_credits_matching_success(top_up, payment, monkeypatch):
    class CountingVerifier(FakeVerifier):
        calls = 0

        def verify(self, message):
            self.calls += 1
            return super().verify(message)

    verifier = CountingVerifier(payment)
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS", {"simulated": verifier}
    )
    assert process_provider_callback("simulated", {}) == CallbackDecision.MATCHED
    assert verifier.calls == 1
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 100


def test_entry_pending_does_not_credit(top_up, payment, monkeypatch):
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS",
        {"simulated": FakeVerifier(replace(payment, status="pending"))},
    )
    assert process_provider_callback("simulated", {}) == CallbackDecision.RETRY
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
