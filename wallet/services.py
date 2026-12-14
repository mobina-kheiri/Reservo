from django.db import transaction

from wallet.exceptions import (
    BalanceLimitError,
    InsufficientBalanceError,
    InvalidBalanceChangeError,
    WalletNotFoundError,
)
from wallet.models import Wallet, WalletTransaction

MAX_BALANCE = 2**63 - 1
MIN_AMOUNT = -(2**63)


def change_balance(wallet_id, *, type, amount, booking=None, reason=""):
    """Change one wallet and record it; callers must enforce permissions and retries."""
    if not isinstance(amount, int) or isinstance(amount, bool):
        raise InvalidBalanceChangeError()
    if not MIN_AMOUNT <= amount <= MAX_BALANCE or not isinstance(reason, str):
        raise InvalidBalanceChangeError()

    valid_sign = (
        (
            type in (WalletTransaction.Type.TOP_UP, WalletTransaction.Type.REFUND)
            and amount > 0
        )
        or (type == WalletTransaction.Type.PAYMENT and amount < 0)
        or (
            type == WalletTransaction.Type.ADJUSTMENT and amount != 0 and reason.strip()
        )
    )
    if not valid_sign:
        raise InvalidBalanceChangeError()

    with transaction.atomic():
        try:
            wallet = Wallet.objects.select_for_update().get(pk=wallet_id)
        except Wallet.DoesNotExist as exc:
            raise WalletNotFoundError() from exc

        balance_after = wallet.balance + amount
        if balance_after < 0:
            raise InsufficientBalanceError()
        if balance_after > MAX_BALANCE:
            raise BalanceLimitError()

        wallet.balance = balance_after
        wallet.save(update_fields=["balance"])
        return WalletTransaction.objects.create(
            wallet=wallet,
            type=type,
            amount=amount,
            balance_after=balance_after,
            booking=booking,
            reason=reason,
        )
