from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from django.db import close_old_connections

from wallet.callback_checks import (
    CallbackDecision,
    VerifiedPayment,
    check_callback,
    handle_failed_callback,
)
from wallet.models import TopUp, Wallet, WalletTransaction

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
