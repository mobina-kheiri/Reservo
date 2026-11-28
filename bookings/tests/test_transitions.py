from itertools import product

import pytest

from bookings.models import Booking
from bookings.transitions import is_transition_allowed


@pytest.mark.parametrize(
    "current,target", list(product(Booking.Status.values, repeat=2))
)
def test_booking_status_transitions(current, target):
    expected = (current, target) in {
        ("confirmed", "cancelled"),
        ("confirmed", "completed"),
    }
    assert is_transition_allowed(current, target) is expected


@pytest.mark.parametrize(
    "current,target",
    [("unknown", "completed"), ("confirmed", "unknown"), (None, "cancelled")],
)
def test_unknown_status_is_refused(current, target):
    assert is_transition_allowed(current, target) is False
