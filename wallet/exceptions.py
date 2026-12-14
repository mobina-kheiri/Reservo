class WalletError(Exception):
    """An expected wallet error, independent of HTTP."""

    code = "wallet_error"
    message = "The wallet operation could not be completed."

    def __init__(self):
        super().__init__(self.message)


class InvalidBalanceChangeError(WalletError):
    code = "invalid_balance_change"
    message = "The balance change is invalid."


class InsufficientBalanceError(WalletError):
    code = "insufficient_balance"
    message = "The wallet does not have enough money."


class BalanceLimitError(WalletError):
    code = "balance_limit"
    message = "The wallet balance would exceed its limit."


class WalletNotFoundError(WalletError):
    code = "wallet_not_found"
    message = "The wallet could not be found."
