from django.db import IntegrityError, transaction
from django.db.models import Avg
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from bookings.exceptions import (
    ServiceInactiveError,
    SlotAlreadyBookedError,
    SlotStartedError,
    SlotUnavailableError,
)
from bookings.models import Booking, Review
from businesses.models import BusinessProfile, TimeSlot


def book_time_slot(customer, time_slot):
    """Create a booking and mark its time slot as booked, together."""
    try:
        with transaction.atomic():
            time_slot = TimeSlot.objects.select_for_update().get(pk=time_slot.pk)
            if time_slot.status != TimeSlot.Status.AVAILABLE:
                raise SlotUnavailableError()
            if time_slot.start_time <= timezone.now():
                raise SlotStartedError()
            if not time_slot.service.is_active:
                raise ServiceInactiveError()
            booking = Booking.objects.create(customer=customer, time_slot=time_slot)
            time_slot.status = TimeSlot.Status.BOOKED
            time_slot.save(update_fields=["status"])
    except IntegrityError as exc:
        diagnostics = getattr(exc.__cause__, "diag", None)
        if (
            getattr(diagnostics, "constraint_name", None)
            == "unique_active_booking_per_time_slot"
        ):
            raise SlotAlreadyBookedError() from exc
        raise
    return booking


def cancel_booking(booking, user):
    """Cancel a confirmed booking and free its time slot, together."""
    with transaction.atomic():
        # Shared lock order: slot first, then booking. Check freshly read data.
        time_slot = TimeSlot.objects.select_for_update().get(pk=booking.time_slot_id)
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        booking.time_slot = time_slot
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
        time_slot = TimeSlot.objects.select_for_update().get(pk=booking.time_slot_id)
        booking = Booking.objects.select_for_update().get(pk=booking.pk)
        booking.time_slot = time_slot
        if booking.status != Booking.Status.CONFIRMED:
            raise ValidationError("Only confirmed bookings can be completed.")

        if booking.time_slot.end_time > timezone.now():
            raise ValidationError(
                "A booking can only be completed after its time slot has ended."
            )

        booking.status = Booking.Status.COMPLETED
        booking.save(update_fields=["status"])

    return booking


def update_average_rating(business):
    """Store the average of all the business's reviews.

    The caller must hold the lock on this business row, inside its transaction.
    """
    result = Review.objects.filter(
        booking__time_slot__service__business=business
    ).aggregate(average=Avg("rating"))

    # Avg gives a float (or None with no reviews); the column keeps 2 decimals
    business.average_rating = result["average"]
    business.save(update_fields=["average_rating"])


def create_review(customer, booking, rating, comment=""):
    """Save a review of a completed booking and update the business average."""
    with transaction.atomic():
        business = BusinessProfile.objects.select_for_update().get(
            pk=booking.time_slot.service.business_id
        )

        if booking.customer_id != customer.id:
            raise ValidationError("You can only review your own bookings.")

        if booking.status != Booking.Status.COMPLETED:
            raise ValidationError("Only completed bookings can be reviewed.")

        if Review.objects.filter(booking=booking).exists():
            raise ValidationError("This booking already has a review.")

        review = Review.objects.create(
            booking=booking,
            rating=rating,
            comment=comment,
        )

        update_average_rating(business)

    return review


def update_review(review, rating=None, comment=None):
    """Change a review's rating and/or comment and update the business average."""
    with transaction.atomic():
        business = BusinessProfile.objects.select_for_update().get(
            pk=review.booking.time_slot.service.business_id
        )

        # We may have waited for the lock: start from what the last edit saved
        review.refresh_from_db(fields=["rating", "comment"])

        if rating is not None:
            review.rating = rating
        if comment is not None:
            review.comment = comment

        # update_fields skips auto_now fields unless they are listed
        review.save(update_fields=["rating", "comment", "updated_at"])

        update_average_rating(business)

    return review
