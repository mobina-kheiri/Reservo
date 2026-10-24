import pytest

from accounts.models import User
from bookings.services import book_time_slot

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
