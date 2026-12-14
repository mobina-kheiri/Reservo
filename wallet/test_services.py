from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import pytest
from django.db import close_old_connections

from wallet.exceptions import (
    BalanceLimitError,
    InsufficientBalanceError,
    InvalidBalanceChangeError,
    WalletNotFoundError,
)
from wallet.models import Wallet, WalletTransaction
from wallet.services import MAX_BALANCE, change_balance

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("kind", "amount", "reason", "expected"),
    [
        ("top_up", 50, "", 150),
        ("refund", 20, "", 120),
        ("payment", -30, "", 70),
        ("adjustment", -10, "correction", 90),
    ],
)
def test_change_updates_balance_and_creates_history(
    customer, kind, amount, reason, expected
):
    Wallet.objects.filter(pk=customer.wallet.pk).update(balance=100)
    entry = change_balance(customer.wallet.pk, type=kind, amount=amount, reason=reason)
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == expected
    assert (entry.type, entry.amount, entry.balance_after, entry.reason) == (
        kind,
        amount,
        expected,
        reason,
    )


@pytest.mark.parametrize(
    ("kind", "amount", "reason"),
    [
        ("payment", 1, ""),
        ("refund", -1, ""),
        ("top_up", 0, ""),
        ("adjustment", 1, "  "),
        ("unknown", 1, ""),
        ("top_up", 1.5, ""),
        ("top_up", True, ""),
    ],
)
def test_invalid_change_is_rejected(customer, kind, amount, reason):
    with pytest.raises(InvalidBalanceChangeError):
        change_balance(customer.wallet.pk, type=kind, amount=amount, reason=reason)
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 0
    assert not WalletTransaction.objects.exists()


def test_insufficient_balance_keeps_wallet_and_history_unchanged(customer):
    Wallet.objects.filter(pk=customer.wallet.pk).update(balance=30_000)
    with pytest.raises(InsufficientBalanceError):
        change_balance(customer.wallet.pk, type="payment", amount=-70_000)
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 30_000
    assert not WalletTransaction.objects.exists()


def test_history_failure_rolls_back_balance(customer):
    with (
        patch(
            "wallet.services.WalletTransaction.objects.create",
            side_effect=RuntimeError("failed"),
        ),
        pytest.raises(RuntimeError, match="failed"),
    ):
        change_balance(customer.wallet.pk, type="top_up", amount=100)
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 0
    assert not WalletTransaction.objects.exists()


def test_balance_limit_and_missing_wallet(customer):
    Wallet.objects.filter(pk=customer.wallet.pk).update(balance=MAX_BALANCE)
    with pytest.raises(BalanceLimitError):
        change_balance(customer.wallet.pk, type="top_up", amount=1)
    with pytest.raises(WalletNotFoundError):
        change_balance(999999999, type="top_up", amount=1)
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == MAX_BALANCE
    assert not WalletTransaction.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_payments_cannot_spend_the_same_money(customer):
    wallet_id = customer.wallet.pk
    Wallet.objects.filter(pk=wallet_id).update(balance=100_000)
    barrier = Barrier(2)

    def pay():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                change_balance(wallet_id, type="payment", amount=-70_000)
                return "paid"
            except InsufficientBalanceError:
                return "insufficient"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: pay(), range(2)))
    assert sorted(results) == ["insufficient", "paid"]
    assert Wallet.objects.get(pk=wallet_id).balance == 30_000
    assert WalletTransaction.objects.filter(wallet_id=wallet_id).count() == 1
