from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from businesses.models import BusinessProfile, Category, Service, TimeSlot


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
    time_slot.is_booked = True
    time_slot.save()
    return time_slot
