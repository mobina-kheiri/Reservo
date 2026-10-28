from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from bookings.models import Booking
from businesses.models import TimeSlot


def book_time_slot(customer, time_slot):
    """Create a booking and mark its time slot as booked, together."""
    try:
        with transaction.atomic():
            time_slot = TimeSlot.objects.select_for_update().get(pk=time_slot.pk)
            if time_slot.status != TimeSlot.Status.AVAILABLE:
                raise ValidationError("This time slot is not available.")
            booking = Booking.objects.create(customer=customer, time_slot=time_slot)
            time_slot.status = TimeSlot.Status.BOOKED
            time_slot.save(update_fields=["status"])
    except IntegrityError as exc:
        raise ValidationError("This time slot is already booked.") from exc
    return booking


def cancel_booking(booking, user):
    """Cancel a confirmed booking and free its time slot, together."""
    with transaction.atomic():
        # Checks run inside the transaction: in Phase 2 a row lock
        # (select_for_update) goes first, so they never see a stale status.
        if booking.status != Booking.Status.CONFIRMED:
            raise ValidationError("Only confirmed bookings can be cancelled.")
        if booking.time_slot.start_time <= timezone.now():
            raise ValidationError(
                "A booking cannot be cancelled after its time slot has started."
            )

        booking.status = Booking.Status.CANCELLED
        booking.cancelled_at = timezone.now()
        booking.cancelled_by = user
        booking.save(update_fields=["status", "cancelled_at", "cancelled_by"])

        booking.time_slot.status = TimeSlot.Status.AVAILABLE
        booking.time_slot.save(update_fields=["status"])

    return booking


def complete_booking(booking):
    """Complete a confirmed booking after its time slot has ended."""
    with transaction.atomic():
        if booking.status != Booking.Status.CONFIRMED:
            raise ValidationError("Only confirmed bookings can be completed.")

        if booking.time_slot.end_time > timezone.now():
            raise ValidationError(
                "A booking can only be completed after its time slot has ended."
            )

        booking.status = Booking.Status.COMPLETED
        booking.save(update_fields=["status"])

    return booking
