from dataclasses import dataclass
from enum import Enum

from django.db import IntegrityError, transaction

from wallet.callback_checks import (
    CallbackDecision,
    VerifiedPayment,
    _handle_verified_failure,
    _handle_verified_success,
)
from wallet.models import CallbackEventConflict, TopUp, VerifiedCallbackEvent
from wallet.provider_registry import get_provider_verifier


class InvalidVerifiedEventError(Exception):
    """The trusted verifier did not return storable event details."""


class EventFlowInTransactionError(Exception):
    """Event saving must commit before processing begins."""


@dataclass(frozen=True)
class EventSaveResult:
    event: VerifiedCallbackEvent
    conflict: CallbackEventConflict | None = None


class EventProcessingDecision(Enum):
    READY = "ready"
    PROCESSED = "processed"
    REVIEW = "review"
    RETRY = "retry"
    NOT_HANDLED = "not_handled"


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


def process_verified_event(event_id):
    """Process a saved, trusted event without contacting a provider."""
    with transaction.atomic():
        event, decision = lock_event_for_processing(event_id)
        if decision != EventProcessingDecision.READY:
            return decision
        if event.payment_status == VerifiedCallbackEvent.PaymentStatus.PENDING:
            return EventProcessingDecision.NOT_HANDLED

        payment = VerifiedPayment(
            provider=event.provider,
            reference=event.payment_reference,
            amount_toman=event.amount_toman,
            status=event.payment_status,
        )
        if event.payment_status == VerifiedCallbackEvent.PaymentStatus.FAILED:
            result = _handle_verified_failure(payment)
        else:
            result = _handle_verified_success(payment)
        if result == CallbackDecision.RETRY:
            return EventProcessingDecision.RETRY
        if result == CallbackDecision.REVIEW:
            event.processing_status = VerifiedCallbackEvent.ProcessingStatus.REVIEW
            event.save(update_fields=["processing_status"])
            return EventProcessingDecision.REVIEW
        event.processing_status = VerifiedCallbackEvent.ProcessingStatus.PROCESSED
        event.save(update_fields=["processing_status"])
        return EventProcessingDecision.PROCESSED


def save_and_process_callback(provider, message):
    """Commit the verified event before processing it in a separate transaction."""
    connection = transaction.get_connection()
    if connection.in_atomic_block or not connection.get_autocommit():
        raise EventFlowInTransactionError()
    result = save_new_verified_event(provider, message)
    if result.conflict is not None:
        return EventProcessingDecision.REVIEW
    return process_verified_event(result.event.pk)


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
