import pytest
from django.db import transaction
from django.db.transaction import TransactionManagementError

from wallet.callback_events import EventProcessingDecision, lock_event_for_processing
from wallet.models import (
    CallbackEventConflict,
    VerifiedCallbackEvent,
    Wallet,
    WalletTransaction,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def event():
    return VerifiedCallbackEvent.objects.create(
        provider="simulated",
        event_id="event-1",
        payment_reference="ref-1",
        payment_status="succeeded",
        original_amount="100",
        original_unit="toman",
        amount_toman=100,
    )


def add_conflict(event):
    return CallbackEventConflict.objects.create(
        original_event=event,
        payment_reference="ref-1",
        payment_status="succeeded",
        original_amount="80",
        original_unit="toman",
        amount_toman=80,
    )


def test_pending_with_no_conflict_is_ready(event):
    with transaction.atomic():
        locked, decision = lock_event_for_processing(event.pk)
        assert locked.pk == event.pk
        assert decision == EventProcessingDecision.READY
    event.refresh_from_db()
    assert event.processing_status == "pending"


def test_pending_conflict_moves_to_review_without_wallet_changes(event, customer):
    add_conflict(event)
    with transaction.atomic():
        _, decision = lock_event_for_processing(event.pk)
    event.refresh_from_db()
    assert decision == EventProcessingDecision.REVIEW
    assert event.processing_status == "review"
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 0
    assert not WalletTransaction.objects.exists()


@pytest.mark.parametrize(
    "status,decision",
    [
        ("processed", EventProcessingDecision.PROCESSED),
        ("review", EventProcessingDecision.REVIEW),
    ],
)
def test_final_status_is_kept_when_conflict_exists(event, status, decision):
    event.processing_status = status
    event.save(update_fields=["processing_status"])
    add_conflict(event)
    with transaction.atomic():
        _, actual = lock_event_for_processing(event.pk)
    event.refresh_from_db()
    assert actual == decision
    assert event.processing_status == status


@pytest.mark.django_db(transaction=True)
def test_caller_must_hold_transaction(event):
    with pytest.raises(TransactionManagementError):
        lock_event_for_processing(event.pk)
