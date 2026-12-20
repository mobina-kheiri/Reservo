from dataclasses import dataclass
from enum import Enum

from django.db import transaction

from wallet.models import TopUp


class CallbackDecision(Enum):
    MATCHED = "matched"
    RETRY = "retry"
    REVIEW = "review"


@dataclass(frozen=True)
class VerifiedPayment:
    provider: str
    reference: str
    amount_toman: int
    status: str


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
