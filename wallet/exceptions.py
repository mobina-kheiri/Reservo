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


class BookingNotFoundError(WalletError):
    code = "booking_not_found"
    message = "The booking could not be found."


class IdempotencyKeyConflictError(WalletError):
    code = "idempotency_key_conflict"
    message = "This key was already used for a different request."


class RequestStillProcessingError(WalletError):
    code = "request_still_processing"
    message = "This request is still being processed."


class InvalidRequestInputError(WalletError):
    code = "invalid_request_input"
    message = "The request input is not valid."


class WalletAdjustmentPermissionError(WalletError):
    code = "wallet_adjustment_permission_denied"
    message = "You do not have permission to adjust wallet balances."


class TopUpPermissionError(WalletError):
    code = "top_up_permission_denied"
    message = "You cannot start a top-up for this wallet."


class ProviderCallInTransactionError(WalletError):
    code = "provider_call_in_transaction"
    message = "The provider cannot be called inside a database transaction."


class TopUpProviderStateError(WalletError):
    code = "top_up_provider_state"
    message = "The top-up needs review before contacting the provider."


class ProviderReferenceError(WalletError):
    code = "provider_reference_error"
    message = "The provider returned an invalid or conflicting reference."
