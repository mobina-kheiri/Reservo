from datetime import timedelta
from decimal import Decimal

import pytest

from businesses.models import BusinessProfile, Category, Service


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
