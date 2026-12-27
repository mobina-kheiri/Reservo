import pytest
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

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


def test_conflict_preserves_original_and_does_not_move_money(event, customer):
    conflict = CallbackEventConflict.objects.create(
        original_event=event,
        payment_reference="ref-1",
        payment_status="succeeded",
        original_amount="80",
        original_unit="toman",
        amount_toman=80,
    )
    event.refresh_from_db()
    assert event.original_amount == "100"
    assert conflict.original_amount == "80"
    assert conflict.created_at is not None
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 0
    assert not WalletTransaction.objects.exists()
    with pytest.raises(ProtectedError):
        event.delete()


@pytest.mark.parametrize(
    "changes",
    [
        {"payment_reference": " "},
        {"original_amount": ""},
        {"original_unit": " "},
        {"payment_status": "unknown"},
    ],
)
def test_invalid_conflict_details_are_rejected(event, changes):
    values = {
        "original_event": event,
        "payment_reference": "ref-1",
        "payment_status": "succeeded",
        "original_amount": "80",
        "original_unit": "toman",
    }
    values.update(changes)
    with pytest.raises(IntegrityError), transaction.atomic():
        CallbackEventConflict.objects.create(**values)
