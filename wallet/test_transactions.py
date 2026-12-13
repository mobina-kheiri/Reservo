import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from bookings.services import book_time_slot
from wallet.models import WalletTransaction

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("kind", "amount", "reason"),
    [
        ("top_up", 100, ""),
        ("refund", 100, ""),
        ("payment", -100, ""),
        ("adjustment", 100, "correction"),
        ("adjustment", -100, "correction"),
    ],
)
def test_valid_transaction_types(customer, kind, amount, reason):
    entry = WalletTransaction.objects.create(
        wallet=customer.wallet,
        type=kind,
        amount=amount,
        balance_after=100,
        reason=reason,
    )
    assert entry.created_at is not None


@pytest.mark.parametrize(
    ("kind", "amount"),
    [
        ("top_up", -1),
        ("refund", -1),
        ("payment", 1),
        ("adjustment", 0),
        ("top_up", 0),
        ("payment", 0),
        ("refund", 0),
        ("unknown", 1),
    ],
)
def test_database_rejects_invalid_type_and_amount(customer, kind, amount):
    with pytest.raises(IntegrityError), transaction.atomic():
        WalletTransaction.objects.create(
            wallet=customer.wallet,
            type=kind,
            amount=amount,
            balance_after=0,
            reason="correction",
        )


@pytest.mark.parametrize("reason", ["", "   ", "\t\n"])
def test_adjustment_requires_meaningful_reason(customer, reason):
    entry = WalletTransaction(
        wallet=customer.wallet,
        type="adjustment",
        amount=1,
        balance_after=1,
        reason=reason,
    )
    with pytest.raises(ValidationError):
        entry.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        entry.save()


def test_database_rejects_negative_balance_after(customer):
    with pytest.raises(IntegrityError), transaction.atomic():
        WalletTransaction.objects.create(
            wallet=customer.wallet, type="payment", amount=-1, balance_after=-1
        )


def test_transaction_protects_wallet_and_booking(customer, time_slot):
    booking = book_time_slot(customer, time_slot)
    WalletTransaction.objects.create(
        wallet=customer.wallet,
        booking=booking,
        type="payment",
        amount=-1,
        balance_after=0,
    )
    with pytest.raises(ProtectedError):
        customer.wallet.delete()
    with pytest.raises(ProtectedError):
        booking.delete()
