import pytest
from rest_framework.test import APIClient

from accounts.models import User

PASSWORD = "x-Strong-pass-123"


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def anonymous():
    return None


@pytest.fixture
def customer(db):
    return User.objects.create_user(
        "customer@example.com", "customer", PASSWORD, role=User.Role.CUSTOMER
    )


@pytest.fixture
def owner(db):
    return User.objects.create_user(
        "owner@example.com", "owner", PASSWORD, role=User.Role.BUSINESS_OWNER
    )


@pytest.fixture
def other_owner(db):
    return User.objects.create_user(
        "other-owner@example.com",
        "other_owner",
        PASSWORD,
        role=User.Role.BUSINESS_OWNER,
    )
