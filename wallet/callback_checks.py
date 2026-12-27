from dataclasses import dataclass
from enum import Enum

from django.db import transaction

from wallet.models import TopUp, Wallet, WalletTransaction
from wallet.provider_registry import get_provider_verifier
from wallet.services import change_balance


class CallbackDecision(Enum):
    MATCHED = "matched"
    RETRY = "retry"
    REVIEW = "review"


@dataclass(frozen=True)
class VerifiedPayment:
    provider: str
    reference: str
    amount_toman: int | None
    status: str
    event_id: str | None = None
    original_amount: str | None = None
    original_unit: str | None = None


def valid_payment(payment):
    if not isinstance(payment, VerifiedPayment):
        return False
    if (
        not isinstance(payment.amount_toman, int)
        or isinstance(payment.amount_toman, bool)
        or payment.amount_toman <= 0
        or payment.status not in ("pending", "succeeded", "failed")
        or not isinstance(payment.reference, str)
        or not payment.reference.strip()
    ):
        return False

    return isinstance(payment.provider, str) and bool(payment.provider.strip())


def check_callback(message, verifier):
    """Verify and compare without writing; a later writer must recheck under locks."""
    payment = verifier.verify(message)
    if not valid_payment(payment):
        return CallbackDecision.REVIEW
    top_up = TopUp.objects.filter(
        provider=payment.provider, provider_reference=payment.reference
    ).first()
    if top_up is None:
        return CallbackDecision.RETRY
    if payment.amount_toman != top_up.amount:
        return CallbackDecision.REVIEW
    return CallbackDecision.MATCHED


def handle_failed_callback(message, verifier):
    """Handle verified failure only; the verifier must be a trusted adapter."""
    payment = verifier.verify(message)
    return _handle_verified_failure(payment)


def _handle_verified_failure(payment):
    if not valid_payment(payment):
        return CallbackDecision.REVIEW
    if payment.status != "failed":
        return CallbackDecision.REVIEW

    with transaction.atomic():
        top_up = (
            TopUp.objects.select_for_update()
            .filter(provider=payment.provider, provider_reference=payment.reference)
            .first()
        )
        if top_up is None:
            return CallbackDecision.RETRY
        if top_up.amount != payment.amount_toman:
            return CallbackDecision.REVIEW
        if top_up.status == TopUp.Status.COMPLETED:
            return CallbackDecision.REVIEW
        if top_up.status == TopUp.Status.FAILED:
            return CallbackDecision.MATCHED
        if top_up.status != TopUp.Status.PENDING:
            return CallbackDecision.REVIEW
        top_up.status = TopUp.Status.FAILED
        top_up.save(update_fields=["status"])
        return CallbackDecision.MATCHED


def handle_successful_callback(message, verifier):
    """Handle success using a trusted verifier; caller must protect that boundary."""
    payment = verifier.verify(message)
    return _handle_verified_success(payment)


def _handle_verified_success(payment):
    if not valid_payment(payment) or payment.status != "succeeded":
        return CallbackDecision.REVIEW

    candidate = (
        TopUp.objects.filter(
            provider=payment.provider, provider_reference=payment.reference
        )
        .values("pk", "wallet_id")
        .first()
    )
    if candidate is None:
        return CallbackDecision.RETRY

    with transaction.atomic():
        wallet = (
            Wallet.objects.select_for_update().filter(pk=candidate["wallet_id"]).first()
        )
        top_up = TopUp.objects.select_for_update().filter(pk=candidate["pk"]).first()
        if wallet is None or top_up is None:
            return CallbackDecision.RETRY
        if (
            top_up.wallet_id != wallet.pk
            or top_up.provider != payment.provider
            or top_up.provider_reference != payment.reference
            or top_up.amount != payment.amount_toman
        ):
            return CallbackDecision.REVIEW
        if top_up.status == TopUp.Status.COMPLETED:
            return CallbackDecision.MATCHED
        if top_up.status != TopUp.Status.PENDING:
            return CallbackDecision.REVIEW
        entry = change_balance(
            wallet.pk, type=WalletTransaction.Type.TOP_UP, amount=top_up.amount
        )
        top_up.wallet_transaction = entry
        top_up.status = TopUp.Status.COMPLETED
        top_up.save(update_fields=["wallet_transaction", "status"])
        return CallbackDecision.MATCHED


def process_provider_callback(provider, message):
    """Entry point: select a trusted verifier and verify exactly once."""
    verifier = get_provider_verifier(provider)
    payment = verifier.verify(message)
    if not valid_payment(payment) or payment.provider != provider:
        return CallbackDecision.REVIEW
    if payment.status == "failed":
        return _handle_verified_failure(payment)
    if payment.status == "succeeded":
        return _handle_verified_success(payment)
    return CallbackDecision.RETRY
