from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections

from wallet.exceptions import (
    IdempotencyKeyConflictError,
    InvalidRequestInputError,
    TopUpPermissionError,
)
from wallet.models import TopUp, Wallet, WalletTransaction
from wallet.services import start_top_up

pytestmark = pytest.mark.django_db


def start(customer, **changes):
    args = {
        "wallet_id": customer.wallet.pk,
        "amount": 100,
        "provider": "simulated",
        "key": "abc",
    }
    args.update(changes)
    return start_top_up(customer.pk, **args)


def test_start_and_retry_return_same_pending_record(customer):
    first = start(customer)
    retry = start(customer)
    assert first.pk == retry.pk
    assert first.status == "pending"
    assert first.initiated_by == customer
    assert first.idempotency_key == "abc"
    assert first.provider_request_key is not None
    assert retry.provider_request_key == first.provider_request_key
    assert first.provider_reference is None
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 0
    assert not WalletTransaction.objects.exists()
    assert TopUp.objects.count() == 1


def test_new_top_ups_have_different_provider_keys(customer):
    first = start(customer)
    second = start(customer, key="another-key")
    assert first.provider_request_key != second.provider_request_key


def test_different_amount_with_same_key_is_rejected(customer):
    first = start(customer)
    with pytest.raises(IdempotencyKeyConflictError):
        start(customer, amount=200)
    first.refresh_from_db()
    assert first.amount == 100
    assert TopUp.objects.count() == 1


def test_other_users_wallet_is_rejected(customer, owner):
    with pytest.raises(TopUpPermissionError):
        start(customer, wallet_id=owner.wallet.pk)
    assert not TopUp.objects.exists()


def test_inactive_user_cannot_start_or_retry(customer):
    first = start(customer)
    customer.is_active = False
    customer.save(update_fields=["is_active"])
    with pytest.raises(TopUpPermissionError):
        start(customer)
    with pytest.raises(TopUpPermissionError):
        start(customer, key="new-key")
    assert list(TopUp.objects.values_list("pk", flat=True)) == [first.pk]


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": 0},
        {"amount": -1},
        {"amount": True},
        {"key": " "},
        {"provider": "unknown"},
    ],
)
def test_invalid_input_is_rejected_without_record(customer, changes):
    with pytest.raises(InvalidRequestInputError):
        start(customer, **changes)
    assert not TopUp.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_simultaneous_retries_create_one_top_up(customer):
    actor_id, wallet_id = customer.pk, customer.wallet.pk
    barrier = Barrier(2)

    def run():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return start_top_up(
                actor_id,
                wallet_id=wallet_id,
                amount=100,
                provider="simulated",
                key="abc",
            ).pk
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert results[0] == results[1]
    assert TopUp.objects.count() == 1
