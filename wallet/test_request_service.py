from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import pytest
from django.contrib.auth.models import Group, Permission
from django.db import close_old_connections

from bookings.services import book_time_slot
from wallet.exceptions import (
    BookingNotFoundError,
    IdempotencyKeyConflictError,
    InsufficientBalanceError,
    InvalidRequestInputError,
    WalletAdjustmentPermissionError,
    WalletNotFoundError,
)
from wallet.models import BalanceChangeRequest, Wallet, WalletTransaction
from wallet.services import submit_balance_change

pytestmark = pytest.mark.django_db


def submit(customer, **changes):
    data = {
        "key": "abc",
        "wallet_id": customer.wallet.pk,
        "type": "top_up",
        "amount": 100,
    }
    data.update(changes)
    return submit_balance_change(customer.pk, **data)


@pytest.fixture
def adjustment_permission():
    return Permission.objects.get(
        content_type__app_label="wallet", codename="adjust_wallet_balance"
    )


@pytest.mark.parametrize(
    "is_active,is_staff,has_permission",
    [
        (True, True, False),
        (True, False, True),
        (False, True, True),
    ],
)
def test_adjustment_denied_without_all_requirements(
    customer, adjustment_permission, is_active, is_staff, has_permission
):
    customer.is_active = is_active
    customer.is_staff = is_staff
    customer.save(update_fields=["is_active", "is_staff"])
    if has_permission:
        customer.user_permissions.add(adjustment_permission)
    with pytest.raises(WalletAdjustmentPermissionError):
        submit(customer, type="adjustment", amount=100, reason="Correction")
    assert not BalanceChangeRequest.objects.exists()
    assert not WalletTransaction.objects.exists()
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 0


def test_adjustment_permission_checked_again_on_retry(customer, adjustment_permission):
    customer.is_staff = True
    customer.save(update_fields=["is_staff"])
    customer.user_permissions.add(adjustment_permission)
    first = submit(customer, type="adjustment", amount=100, reason="Correction")
    assert first.status == "succeeded"
    assert (
        submit(customer, type="adjustment", amount=100, reason="Correction").pk
        == first.pk
    )

    customer.user_permissions.remove(adjustment_permission)
    with pytest.raises(WalletAdjustmentPermissionError):
        submit(customer, type="adjustment", amount=100, reason="Correction")
    assert BalanceChangeRequest.objects.count() == 1
    assert WalletTransaction.objects.count() == 1
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 100


def test_denial_does_not_consume_key(customer, adjustment_permission):
    customer.is_staff = True
    customer.save(update_fields=["is_staff"])
    with pytest.raises(WalletAdjustmentPermissionError):
        submit(customer, type="adjustment", amount=100, reason="Correction")
    customer.user_permissions.add(adjustment_permission)
    assert (
        submit(customer, type="adjustment", amount=100, reason="Correction").status
        == "succeeded"
    )


def test_staff_can_adjust_with_group_permission(customer, adjustment_permission):
    customer.is_staff = True
    customer.save(update_fields=["is_staff"])
    group = Group.objects.create(name="Wallet adjusters")
    group.permissions.add(adjustment_permission)
    customer.groups.add(group)
    assert (
        submit(customer, type="adjustment", amount=100, reason="Correction").status
        == "succeeded"
    )


def test_success_and_retry_are_saved_once(customer):
    first = submit(customer)
    second = submit(customer)
    assert first.status == "succeeded"
    assert first.pk == second.pk
    assert first.result_transaction.balance_after == 100
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 100
    assert WalletTransaction.objects.count() == 1
    assert BalanceChangeRequest.objects.count() == 1


def test_same_key_with_changed_details_is_rejected(customer):
    submit(customer)
    with pytest.raises(IdempotencyKeyConflictError):
        submit(customer, amount=200)
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 100
    assert WalletTransaction.objects.count() == 1


def test_expected_failure_is_saved_and_replayed(customer):
    first = submit(customer, type="payment", amount=-70_000)
    assert first.status == "failed"
    assert first.error_code == "insufficient_balance"
    Wallet.objects.filter(pk=customer.wallet.pk).update(balance=100_000)
    second = submit(customer, type="payment", amount=-70_000)
    assert second.pk == first.pk
    assert second.error_code == first.error_code
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 100_000
    assert not WalletTransaction.objects.exists()


def test_expected_failure_after_wallet_update_rolls_back_balance(customer):
    with patch(
        "wallet.services.WalletTransaction.objects.create",
        side_effect=InsufficientBalanceError(),
    ):
        record = submit(customer)
    assert record.status == "failed"
    assert record.error_code == "insufficient_balance"
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 0
    assert not WalletTransaction.objects.exists()


def test_unexpected_error_rolls_back_request_and_allows_retry(customer):
    with (
        patch(
            "wallet.services.WalletTransaction.objects.create",
            side_effect=RuntimeError("failure"),
        ),
        pytest.raises(RuntimeError, match="failure"),
    ):
        submit(customer)
    assert not BalanceChangeRequest.objects.exists()
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 0
    assert submit(customer).status == "succeeded"


@pytest.mark.parametrize(
    "overrides,error",
    [
        ({"amount": "hello"}, InvalidRequestInputError),
        ({"wallet_id": 999999999}, WalletNotFoundError),
        ({"booking_id": 999999999}, BookingNotFoundError),
    ],
)
def test_invalid_or_missing_input_does_not_save_key(customer, overrides, error):
    with pytest.raises(error):
        submit(customer, **overrides)
    assert not BalanceChangeRequest.objects.exists()
    assert not WalletTransaction.objects.exists()


def test_storable_invalid_change_saves_expected_failure(customer):
    record = submit(customer, type="payment", amount=1)
    assert record.status == "failed"
    assert record.error_code == "invalid_balance_change"


def test_request_keeps_booking_link(customer, time_slot):
    booking = book_time_slot(customer, time_slot)
    record = submit(customer, booking_id=booking.pk)
    assert record.booking_id == booking.pk
    assert record.result_transaction.booking_id == booking.pk
    assert submit(customer, booking_id=booking.pk).pk == record.pk


def test_key_is_separate_for_each_actor(customer, owner):
    first = submit(customer)
    second = submit_balance_change(
        owner.pk, key="abc", wallet_id=owner.wallet.pk, type="top_up", amount=200
    )
    assert first.pk != second.pk
    assert second.result_transaction.balance_after == 200
    assert WalletTransaction.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_key_creates_one_change(customer):
    actor_id, wallet_id = customer.pk, customer.wallet.pk
    barrier = Barrier(2)

    def run():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return submit_balance_change(
                actor_id, key="abc", wallet_id=wallet_id, type="top_up", amount=100
            ).pk
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert results[0] == results[1]
    assert BalanceChangeRequest.objects.count() == 1
    assert WalletTransaction.objects.count() == 1
    assert Wallet.objects.get(pk=wallet_id).balance == 100
