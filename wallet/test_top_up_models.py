import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from wallet.models import TopUp, WalletTransaction

pytestmark = pytest.mark.django_db


def make_top_up(customer, **changes):
    values = {"wallet": customer.wallet, "amount": 100, "provider": "simulated"}
    values.update(changes)
    return TopUp.objects.create(**values)


def test_new_top_ups_are_pending_and_can_have_no_reference(customer):
    first = make_top_up(customer)
    second = make_top_up(customer)
    assert first.status == "pending"
    assert first.provider_reference is None and second.provider_reference is None
    assert first.created_at is not None
    assert customer.wallet.balance == 0


@pytest.mark.parametrize("amount", [0, -1])
def test_nonpositive_amount_rejected_by_python_and_database(customer, amount):
    entry = TopUp(wallet=customer.wallet, amount=amount, provider="simulated")
    with pytest.raises(ValidationError):
        entry.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        entry.save()


def test_provider_reference_is_unique_and_not_blank(customer):
    make_top_up(customer, provider_reference="123")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_top_up(customer, provider_reference="123")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_top_up(customer, provider_reference="  ")


def test_status_must_match_transaction_link(customer):
    entry = WalletTransaction.objects.create(
        wallet=customer.wallet, type="top_up", amount=100, balance_after=100
    )
    for fields in [
        {"status": "completed"},
        {"status": "pending", "wallet_transaction": entry},
        {"status": "failed", "wallet_transaction": entry},
    ]:
        top_up = TopUp(
            wallet=customer.wallet, amount=100, provider="simulated", **fields
        )
        with pytest.raises(ValidationError):
            top_up.full_clean()
        with pytest.raises(IntegrityError), transaction.atomic():
            top_up.save()
    completed = make_top_up(customer, status="completed", wallet_transaction=entry)
    with pytest.raises(IntegrityError), transaction.atomic():
        make_top_up(customer, status="completed", wallet_transaction=entry)
    with pytest.raises(ProtectedError):
        entry.delete()
    with pytest.raises(ProtectedError):
        customer.wallet.delete()
    assert completed.wallet_transaction == entry


@pytest.mark.parametrize("difference", ["wallet", "amount", "type"])
def test_python_validation_rejects_mismatched_transaction(customer, owner, difference):
    entry = WalletTransaction.objects.create(
        wallet=customer.wallet, type="top_up", amount=100, balance_after=100
    )
    if difference == "wallet":
        entry.wallet = owner.wallet
    elif difference == "amount":
        entry.amount = 99
    else:
        entry.type = "refund"
    entry.save()
    top_up = TopUp(
        wallet=customer.wallet,
        amount=100,
        provider="simulated",
        status="completed",
        wallet_transaction=entry,
    )
    with pytest.raises(ValidationError):
        top_up.full_clean()
