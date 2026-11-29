from bookings.models import Booking


def get_booking_for_update(booking_id):
    """Load and lock a booking; the caller must be inside transaction.atomic()."""
    return Booking.objects.select_for_update().get(pk=booking_id)
