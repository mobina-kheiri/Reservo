from dataclasses import replace
from unittest.mock import patch

import pytest
from django.db import transaction

from wallet.callback_checks import VerifiedPayment
from wallet.callback_events import (
    EventFlowInTransactionError,
    EventProcessingDecision,
    process_verified_event,
    save_and_process_callback,
)
from wallet.models import (
    CallbackEventConflict,
    TopUp,
    VerifiedCallbackEvent,
    Wallet,
    WalletTransaction,
)

pytestmark = pytest.mark.django_db(transaction=True)


class FakeVerifier:
    def __init__(self, payment):
        self.payment = payment
        self.calls = 0

    def verify(self, message):
        self.calls += 1
        return self.payment


@pytest.fixture
def top_up(customer):
    return TopUp.objects.create(
        wallet=customer.wallet,
        amount=100,
        provider="simulated",
        provider_reference="ref-1",
    )


@pytest.fixture
def verifier(monkeypatch):
    payment = VerifiedPayment(
        "simulated", "ref-1", 100, "succeeded", "event-1", "100", "toman"
    )
    verifier = FakeVerifier(payment)
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS", {"simulated": verifier}
    )
    return verifier


def test_saves_then_processes_and_matching_retry_does_not_credit_twice(
    top_up, verifier
):
    assert (
        save_and_process_callback("simulated", {}) == EventProcessingDecision.PROCESSED
    )
    assert (
        save_and_process_callback("simulated", {}) == EventProcessingDecision.PROCESSED
    )
    assert verifier.calls == 2
    assert VerifiedCallbackEvent.objects.count() == 1
    assert WalletTransaction.objects.count() == 1
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 100


def test_rejects_outer_transaction_before_verification(top_up, verifier):
    with transaction.atomic(), pytest.raises(EventFlowInTransactionError):
        save_and_process_callback("simulated", {})
    assert verifier.calls == 0
    assert not VerifiedCallbackEvent.objects.exists()


def test_rejects_disabled_autocommit_before_verification(verifier):
    transaction.set_autocommit(False)
    try:
        with pytest.raises(EventFlowInTransactionError):
            save_and_process_callback("simulated", {})
    finally:
        transaction.rollback()
        transaction.set_autocommit(True)
    assert verifier.calls == 0
    assert not VerifiedCallbackEvent.objects.exists()


def test_processing_error_keeps_committed_event_for_later_retry(top_up, verifier):
    original_save = VerifiedCallbackEvent.save

    def fail_processing_save(self, *args, **kwargs):
        if self.pk is not None:
            raise RuntimeError("failure")
        return original_save(self, *args, **kwargs)

    with (
        patch.object(VerifiedCallbackEvent, "save", fail_processing_save),
        pytest.raises(RuntimeError),
    ):
        save_and_process_callback("simulated", {})
    event = VerifiedCallbackEvent.objects.get()
    top_up.refresh_from_db()
    assert event.processing_status == "pending"
    assert top_up.status == "pending"
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()
    assert process_verified_event(event.pk) == EventProcessingDecision.PROCESSED
    assert verifier.calls == 1


def test_conflict_is_saved_and_not_processed(top_up, verifier):
    with (
        patch(
            "wallet.callback_events.process_verified_event",
            side_effect=RuntimeError("stopped"),
        ),
        pytest.raises(RuntimeError),
    ):
        save_and_process_callback("simulated", {})
    verifier.payment = replace(verifier.payment, amount_toman=80, original_amount="80")
    assert save_and_process_callback("simulated", {}) == EventProcessingDecision.REVIEW
    assert CallbackEventConflict.objects.count() == 1
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()
