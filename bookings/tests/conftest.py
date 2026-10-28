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


@pytest.fixture
def staff_user(db):
    # Our own: pytest-django's admin_user calls create_superuser() without a
    # username, which our UserManager requires
    return User.objects.create_superuser(
        "staff@example.com", "staff", PASSWORD, first_name="Staff"
    )
