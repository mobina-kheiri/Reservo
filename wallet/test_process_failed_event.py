from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import pytest
from django.db import close_old_connections

from wallet.callback_events import EventProcessingDecision, process_verified_event
from wallet.models import (
    CallbackEventConflict,
    TopUp,
    VerifiedCallbackEvent,
    Wallet,
    WalletTransaction,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def top_up(customer):
    return TopUp.objects.create(
        wallet=customer.wallet,
        amount=100,
        provider="simulated",
        provider_reference="ref-1",
    )


@pytest.fixture
def event():
    return VerifiedCallbackEvent.objects.create(
        provider="simulated",
        event_id="event-1",
        payment_reference="ref-1",
        payment_status="failed",
        original_amount="100",
        original_unit="toman",
        amount_toman=100,
    )


def test_failure_marks_top_up_and_event_and_replays(top_up, event):
    assert process_verified_event(event.pk) == EventProcessingDecision.PROCESSED
    assert process_verified_event(event.pk) == EventProcessingDecision.PROCESSED
    top_up.refresh_from_db()
    event.refresh_from_db()
    assert top_up.status == "failed"
    assert event.processing_status == "processed"
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()


def test_missing_top_up_stays_pending_for_retry(event):
    assert process_verified_event(event.pk) == EventProcessingDecision.RETRY
    event.refresh_from_db()
    assert event.processing_status == "pending"


def test_mismatched_amount_moves_event_to_review(top_up, event):
    event.amount_toman = 80
    event.save(update_fields=["amount_toman"])
    assert process_verified_event(event.pk) == EventProcessingDecision.REVIEW
    top_up.refresh_from_db()
    event.refresh_from_db()
    assert top_up.status == "pending"
    assert event.processing_status == "review"


def test_conflict_prevents_top_up_change(top_up, event):
    CallbackEventConflict.objects.create(
        original_event=event,
        payment_reference="ref-1",
        payment_status="failed",
        original_amount="80",
        original_unit="toman",
        amount_toman=80,
    )
    assert process_verified_event(event.pk) == EventProcessingDecision.REVIEW
    top_up.refresh_from_db()
    assert top_up.status == "pending"


def test_event_save_error_rolls_back_top_up(top_up, event):
    with (
        patch.object(
            VerifiedCallbackEvent, "save", side_effect=RuntimeError("failure")
        ),
        pytest.raises(RuntimeError),
    ):
        process_verified_event(event.pk)
    top_up.refresh_from_db()
    event.refresh_from_db()
    assert top_up.status == "pending"
    assert event.processing_status == "pending"


def test_pending_event_is_not_processed(top_up, event):
    event.payment_status = "pending"
    event.save(update_fields=["payment_status"])
    assert process_verified_event(event.pk) == EventProcessingDecision.NOT_HANDLED
    event.refresh_from_db()
    assert event.processing_status == "pending"


@pytest.mark.django_db(transaction=True)
def test_concurrent_workers_process_one_failure(top_up, event):
    event_id = event.pk
    barrier = Barrier(2)

    def run():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return process_verified_event(event_id)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert results == [
        EventProcessingDecision.PROCESSED,
        EventProcessingDecision.PROCESSED,
    ]
    top_up.refresh_from_db()
    event.refresh_from_db()
    assert top_up.status == "failed"
    assert event.processing_status == "processed"
    assert not WalletTransaction.objects.exists()


def test_success_event_credits_once_and_replays(top_up, event):
    event.payment_status = "succeeded"
    event.save(update_fields=["payment_status"])
    assert process_verified_event(event.pk) == EventProcessingDecision.PROCESSED
    assert process_verified_event(event.pk) == EventProcessingDecision.PROCESSED
    top_up.refresh_from_db()
    event.refresh_from_db()
    assert top_up.status == "completed"
    assert top_up.wallet_transaction.amount == 100
    assert event.processing_status == "processed"
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 100
    assert WalletTransaction.objects.count() == 1


def test_event_save_error_rolls_back_success_credit(top_up, event):
    event.payment_status = "succeeded"
    event.save(update_fields=["payment_status"])
    with (
        patch.object(
            VerifiedCallbackEvent, "save", side_effect=RuntimeError("failure")
        ),
        pytest.raises(RuntimeError),
    ):
        process_verified_event(event.pk)
    top_up.refresh_from_db()
    event.refresh_from_db()
    assert top_up.status == "pending"
    assert event.processing_status == "pending"
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()


def test_success_event_with_mismatched_amount_needs_review(top_up, event):
    event.payment_status = "succeeded"
    event.amount_toman = 80
    event.save(update_fields=["payment_status", "amount_toman"])
    assert process_verified_event(event.pk) == EventProcessingDecision.REVIEW
    event.refresh_from_db()
    top_up.refresh_from_db()
    assert event.processing_status == "review"
    assert top_up.status == "pending"
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()


def test_success_event_with_missing_top_up_stays_pending(event):
    event.payment_status = "succeeded"
    event.save(update_fields=["payment_status"])
    assert process_verified_event(event.pk) == EventProcessingDecision.RETRY
    event.refresh_from_db()
    assert event.processing_status == "pending"


@pytest.mark.django_db(transaction=True)
def test_concurrent_workers_credit_success_once(top_up, event):
    event.payment_status = "succeeded"
    event.save(update_fields=["payment_status"])
    event_id = event.pk
    barrier = Barrier(2)

    def run():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return process_verified_event(event_id)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert results == [
        EventProcessingDecision.PROCESSED,
        EventProcessingDecision.PROCESSED,
    ]
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 100
    assert WalletTransaction.objects.count() == 1
