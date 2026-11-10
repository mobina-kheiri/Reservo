from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from businesses.models import BusinessProfile, Category, Service, TimeSlot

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
        "customer@example.com",
        "customer",
        PASSWORD,
        role=User.Role.CUSTOMER,
        first_name="Sara",
        last_name="Ahmadi",
        phone_number="+98 912 000 0000",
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


@pytest.fixture
def category(db):
    return Category.objects.create(name="Salon", slug="salon")


@pytest.fixture
def business(owner, category):
    return BusinessProfile.objects.create(
        owner=owner, category=category, name="Salon One", city="Tehran"
    )


@pytest.fixture
def service(business):
    return Service.objects.create(
        business=business,
        name="Haircut",
        duration=timedelta(minutes=30),
        price=Decimal("20.00"),
    )


@pytest.fixture
def time_slot(service):
    # 10:00 UTC, three days from now: always in the future
    start = (timezone.now() + timedelta(days=3)).replace(
        hour=10, minute=0, second=0, microsecond=0
    )
    return TimeSlot.objects.create(
        service=service, start_time=start, end_time=start + service.duration
    )


@pytest.fixture
def booked_time_slot(time_slot):
    time_slot.status = TimeSlot.Status.BOOKED
    time_slot.save()
    return time_slot


@pytest.fixture
def closed_time_slot(time_slot):
    time_slot.status = TimeSlot.Status.CLOSED
    time_slot.save()
    return time_slot


@pytest.fixture
def inactive_service(service):
    service.is_active = False
    service.save()
    return service
