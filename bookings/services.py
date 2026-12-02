from django.db import IntegrityError, transaction
from django.db.models import Avg
from django.utils import timezone

from bookings.exceptions import (
    CancellationNotAllowedError,
    CancellationTooLateError,
    CompletionNotAllowedError,
    CompletionTooEarlyError,
    ReviewAlreadyExistsError,
    ReviewBookingNotCompletedError,
    ReviewOwnershipError,
    ServiceInactiveError,
    SlotAlreadyBookedError,
    SlotStartedError,
    SlotUnavailableError,
)
from bookings.models import Booking, Review
from bookings.repositories import get_booking_for_update
from bookings.transitions import is_transition_allowed
from businesses.models import TimeSlot
from businesses.repositories import (
    get_business_for_update,
    get_service_for_update,
    get_time_slot_for_update,
)


def book_time_slot(customer, time_slot):
    """Create a booking and mark its time slot as booked, together."""
    try:
        with transaction.atomic():
            time_slot = get_time_slot_for_update(time_slot.pk)
            # Slot first, service second; recheck time after any lock wait.
            service = get_service_for_update(time_slot.service_id)
            time_slot.service = service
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
        time_slot = get_time_slot_for_update(booking.time_slot_id)
        booking = get_booking_for_update(booking.pk)
        booking.time_slot = time_slot
        if not is_transition_allowed(booking.status, Booking.Status.CANCELLED):
            raise CancellationNotAllowedError()
        if booking.time_slot.start_time <= timezone.now():
            raise CancellationTooLateError()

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
        time_slot = get_time_slot_for_update(booking.time_slot_id)
        booking = get_booking_for_update(booking.pk)
        booking.time_slot = time_slot
        if not is_transition_allowed(booking.status, Booking.Status.COMPLETED):
            raise CompletionNotAllowedError()

        if booking.time_slot.end_time > timezone.now():
            raise CompletionTooEarlyError()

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
        business = get_business_for_update(booking.time_slot.service.business_id)

        if booking.customer_id != customer.id:
            raise ReviewOwnershipError()

        if booking.status != Booking.Status.COMPLETED:
            raise ReviewBookingNotCompletedError()

        if Review.objects.filter(booking=booking).exists():
            raise ReviewAlreadyExistsError()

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
        business = get_business_for_update(review.booking.time_slot.service.business_id)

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
