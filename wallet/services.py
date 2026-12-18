from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import transaction

from bookings.models import Booking
from wallet.exceptions import (
    BalanceLimitError,
    BookingNotFoundError,
    IdempotencyKeyConflictError,
    InsufficientBalanceError,
    InvalidBalanceChangeError,
    InvalidRequestInputError,
    ProviderCallInTransactionError,
    ProviderReferenceError,
    RequestStillProcessingError,
    TopUpPermissionError,
    TopUpProviderStateError,
    WalletAdjustmentPermissionError,
    WalletNotFoundError,
)
from wallet.models import BalanceChangeRequest, TopUp, Wallet, WalletTransaction

MAX_BALANCE = 2**63 - 1
MIN_AMOUNT = -(2**63)


def validate_request_input(*, key, type, amount, reason):
    """Reject values that cannot be stored before recording a request."""
    if not isinstance(key, str) or not key.strip() or len(key) > 255 or "\x00" in key:
        raise InvalidRequestInputError()
    if not isinstance(type, str) or len(type) > 20 or "\x00" in type:
        raise InvalidRequestInputError()
    if (
        not isinstance(amount, int)
        or isinstance(amount, bool)
        or not MIN_AMOUNT <= amount <= MAX_BALANCE
    ):
        raise InvalidRequestInputError()
    if not isinstance(reason, str) or "\x00" in reason:
        raise InvalidRequestInputError()


def lock_request_actor(actor_id):
    """Lock the actor; caller must use transaction.atomic()."""
    return get_user_model().objects.select_for_update().get(pk=actor_id)


def start_top_up(actor_id, *, wallet_id, amount, provider, key):
    """Create a pending top-up or return the existing one; do not contact a provider."""
    validate_request_input(key=key, type=provider, amount=amount, reason="")
    if (
        any(
            not isinstance(value, int)
            or isinstance(value, bool)
            or not 1 <= value <= MAX_BALANCE
            for value in (actor_id, wallet_id)
        )
        or amount <= 0
        or provider not in TopUp.Provider.values
    ):
        raise InvalidRequestInputError()

    with transaction.atomic():
        actor = lock_request_actor(actor_id)
        if not actor.is_active:
            raise TopUpPermissionError()
        wallet = (
            Wallet.objects.select_for_update()
            .filter(pk=wallet_id, user_id=actor.pk)
            .first()
        )
        if wallet is None:
            raise TopUpPermissionError()
        existing = TopUp.objects.filter(initiated_by=actor, idempotency_key=key).first()
        if existing is not None:
            if (existing.wallet_id, existing.amount, existing.provider) != (
                wallet_id,
                amount,
                provider,
            ):
                raise IdempotencyKeyConflictError()
            return existing
        return TopUp.objects.create(
            wallet=wallet,
            initiated_by=actor,
            idempotency_key=key,
            provider_request_key=uuid4(),
            amount=amount,
            provider=provider,
        )


def start_provider_payment(top_up_id, provider):
    """Use a trusted provider adapter after commit; do not verify or credit payment."""
    connection = transaction.get_connection()
    if connection.in_atomic_block or not connection.get_autocommit():
        raise ProviderCallInTransactionError()

    top_up = TopUp.objects.get(pk=top_up_id)
    if top_up.status != TopUp.Status.PENDING or top_up.provider_request_key is None:
        raise TopUpProviderStateError()
    if top_up.provider_reference is not None:
        return top_up

    original = (
        top_up.wallet_id,
        top_up.amount,
        top_up.provider,
        top_up.provider_request_key,
    )
    reference = provider.start_payment(top_up.provider_request_key, top_up.amount)
    if (
        not isinstance(reference, str)
        or not reference.strip()
        or len(reference) > 255
        or "\x00" in reference
    ):
        raise ProviderReferenceError()

    with transaction.atomic():
        current = TopUp.objects.select_for_update().get(pk=top_up_id)
        if (
            current.status != TopUp.Status.PENDING
            or (
                current.wallet_id,
                current.amount,
                current.provider,
                current.provider_request_key,
            )
            != original
        ):
            raise TopUpProviderStateError()
        if current.provider_reference is not None:
            if current.provider_reference != reference:
                raise ProviderReferenceError()
            return current
        current.provider_reference = reference
        current.save(update_fields=["provider_reference"])
        return current


def check_existing_request(existing, *, wallet_id, type, amount, booking_id, reason):
    """Check a record already found by actor and key; do not change the wallet."""
    matches = (
        existing.wallet_id == wallet_id
        and existing.type == type
        and isinstance(amount, int)
        and not isinstance(amount, bool)
        and existing.amount == amount
        and existing.booking_id == booking_id
        and existing.reason == reason
    )
    if not matches:
        raise IdempotencyKeyConflictError()
    if existing.status == BalanceChangeRequest.Status.PROCESSING:
        raise RequestStillProcessingError()
    return existing


def submit_balance_change(
    actor_id, *, key, wallet_id, type, amount, booking_id=None, reason=""
):
    """Record one change or replay its result; callers must enforce other permissions."""
    validate_request_input(key=key, type=type, amount=amount, reason=reason)
    ids = (
        (actor_id, wallet_id)
        if booking_id is None
        else (actor_id, wallet_id, booking_id)
    )
    if any(
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= MAX_BALANCE
        for value in ids
    ):
        raise InvalidRequestInputError()

    with transaction.atomic():
        actor = lock_request_actor(actor_id)
        if type == WalletTransaction.Type.ADJUSTMENT and not (
            actor.is_active
            and actor.is_staff
            and actor.has_perm("wallet.adjust_wallet_balance")
        ):
            raise WalletAdjustmentPermissionError()
        existing = BalanceChangeRequest.objects.filter(actor=actor, key=key).first()
        if existing is not None:
            return check_existing_request(
                existing,
                wallet_id=wallet_id,
                type=type,
                amount=amount,
                booking_id=booking_id,
                reason=reason,
            )

        try:
            wallet = Wallet.objects.select_for_update().get(pk=wallet_id)
        except Wallet.DoesNotExist as exc:
            raise WalletNotFoundError() from exc

        booking = None
        if booking_id is not None:
            try:
                booking = Booking.objects.select_for_update().get(pk=booking_id)
            except Booking.DoesNotExist as exc:
                raise BookingNotFoundError() from exc

        request_record = BalanceChangeRequest.objects.create(
            actor=actor,
            key=key,
            wallet=wallet,
            type=type,
            amount=amount,
            booking=booking,
            reason=reason,
        )
        try:
            result = change_balance(
                wallet_id, type=type, amount=amount, booking=booking, reason=reason
            )
        except (
            InvalidBalanceChangeError,
            InsufficientBalanceError,
            BalanceLimitError,
        ) as exc:
            request_record.status = BalanceChangeRequest.Status.FAILED
            request_record.error_code = exc.code
            request_record.error_message = exc.message
            request_record.save(update_fields=["status", "error_code", "error_message"])
        else:
            request_record.status = BalanceChangeRequest.Status.SUCCEEDED
            request_record.result_transaction = result
            request_record.save(update_fields=["status", "result_transaction"])
        return request_record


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
