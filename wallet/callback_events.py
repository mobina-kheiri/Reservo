from dataclasses import dataclass
from enum import Enum

from django.db import IntegrityError, transaction

from wallet.callback_checks import VerifiedPayment
from wallet.models import CallbackEventConflict, TopUp, VerifiedCallbackEvent
from wallet.provider_registry import get_provider_verifier


class InvalidVerifiedEventError(Exception):
    """The trusted verifier did not return storable event details."""


@dataclass(frozen=True)
class EventSaveResult:
    event: VerifiedCallbackEvent
    conflict: CallbackEventConflict | None = None


class EventProcessingDecision(Enum):
    READY = "ready"
    PROCESSED = "processed"
    REVIEW = "review"


def lock_event_for_processing(event_id):
    """Lock and check an event; caller must hold transaction.atomic() throughout use."""
    event = VerifiedCallbackEvent.objects.select_for_update().get(pk=event_id)
    if event.processing_status == VerifiedCallbackEvent.ProcessingStatus.PROCESSED:
        return event, EventProcessingDecision.PROCESSED
    if event.processing_status == VerifiedCallbackEvent.ProcessingStatus.REVIEW:
        return event, EventProcessingDecision.REVIEW
    if event.conflicts.exists():
        event.processing_status = VerifiedCallbackEvent.ProcessingStatus.REVIEW
        event.save(update_fields=["processing_status"])
        return event, EventProcessingDecision.REVIEW
    return event, EventProcessingDecision.READY


def save_new_verified_event(provider, message):
    """Verify through the registry and save a new event without moving money.

    The caller must not process a result with a conflict.
    """
    verifier = get_provider_verifier(provider)
    payment = verifier.verify(message)
    if not isinstance(payment, VerifiedPayment) or payment.provider != provider:
        raise InvalidVerifiedEventError()

    fields = (
        (payment.provider, 20),
        (payment.event_id, 255),
        (payment.reference, 255),
        (payment.original_amount, 255),
        (payment.original_unit, 50),
    )
    if any(
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or "\x00" in value
        for value, limit in fields
    ):
        raise InvalidVerifiedEventError()
    if (
        payment.provider not in TopUp.Provider.values
        or payment.status not in VerifiedCallbackEvent.PaymentStatus.values
    ):
        raise InvalidVerifiedEventError()
    amount = payment.amount_toman
    if amount is not None and (
        not isinstance(amount, int)
        or isinstance(amount, bool)
        or not 1 <= amount <= 2**63 - 1
    ):
        raise InvalidVerifiedEventError()

    values = {
        "provider": payment.provider,
        "event_id": payment.event_id,
        "payment_reference": payment.reference,
        "payment_status": payment.status,
        "original_amount": payment.original_amount,
        "original_unit": payment.original_unit,
        "amount_toman": amount,
        "processing_status": (
            VerifiedCallbackEvent.ProcessingStatus.REVIEW
            if amount is None
            else VerifiedCallbackEvent.ProcessingStatus.PENDING
        ),
    }
    detail_fields = (
        "payment_reference",
        "payment_status",
        "original_amount",
        "original_unit",
        "amount_toman",
    )
    with transaction.atomic():
        try:
            with transaction.atomic():
                event = VerifiedCallbackEvent.objects.create(**values)
            return EventSaveResult(event=event)
        except IntegrityError as exc:
            diagnostic = getattr(exc.__cause__, "diag", None)
            if (
                getattr(diagnostic, "constraint_name", None)
                != "callback_event_provider_id_unique"
            ):
                raise

        existing = VerifiedCallbackEvent.objects.select_for_update().get(
            provider=payment.provider, event_id=payment.event_id
        )
        if any(getattr(existing, field) != values[field] for field in detail_fields):
            details = {field: values[field] for field in detail_fields}
            conflict, _ = CallbackEventConflict.objects.get_or_create(
                original_event=existing, **details
            )
            return EventSaveResult(event=existing, conflict=conflict)
        return EventSaveResult(event=existing)
