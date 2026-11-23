from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from accounts.models import User
from bookings.services import book_time_slot, complete_booking, create_review
from businesses.models import TimeSlot

PASSWORD = "x-Strong-pass-123"


@pytest.fixture
def other_customer(db):
    return User.objects.create_user(
        "other-customer@example.com",
        "other_customer",
        PASSWORD,
        role=User.Role.CUSTOMER,
    )


@pytest.fixture
def booking(customer, time_slot):
    # Made the real way, so test data looks like real data
    return book_time_slot(customer, time_slot)


@pytest.fixture
def completed_booking(customer, service):
    start = timezone.now() - timedelta(days=1)
    ended_slot = TimeSlot.objects.create(
        service=service, start_time=start, end_time=start + service.duration
    )
    with patch(
        "bookings.services.timezone.now", return_value=start - timedelta(hours=1)
    ):
        booking = book_time_slot(customer, ended_slot)
    return complete_booking(booking)


@pytest.fixture
def review(customer, completed_booking):
    return create_review(customer, completed_booking, 4, "Good")


@pytest.fixture
def staff_user(db):
    # Our own: pytest-django's admin_user calls create_superuser() without a
    # username, which our UserManager requires
    return User.objects.create_superuser(
        "staff@example.com", "staff", PASSWORD, first_name="Staff"
    )
