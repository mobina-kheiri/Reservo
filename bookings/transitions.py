"""Allowed booking status changes; time rules and writes belong to services."""

from bookings.models import Booking

ALLOWED_TRANSITIONS = {
    Booking.Status.CONFIRMED: frozenset(
        {Booking.Status.CANCELLED, Booking.Status.COMPLETED}
    ),
    Booking.Status.CANCELLED: frozenset(),
    Booking.Status.COMPLETED: frozenset(),
}


def is_transition_allowed(current_status, target_status):
    """Return False for any transition not explicitly allowed."""
    return target_status in ALLOWED_TRANSITIONS.get(current_status, frozenset())
