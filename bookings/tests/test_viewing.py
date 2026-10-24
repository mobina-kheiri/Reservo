from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils.dateparse import parse_datetime

from bookings.services import book_time_slot
from businesses.models import TimeSlot

pytestmark = pytest.mark.django_db

BOOKINGS_URL = "/api/v1/bookings/"


def booking_url(booking):
    return f"{BOOKINGS_URL}{booking.id}/"


def listed_ids(response):
    return [item["id"] for item in response.data]


def test_customer_sees_own_booking(api_client, customer, booking):
    api_client.force_authenticate(customer)

    list_response = api_client.get(BOOKINGS_URL)
    detail_response = api_client.get(booking_url(booking))

    assert listed_ids(list_response) == [booking.id]
    assert detail_response.status_code == 200


def test_owner_sees_bookings_for_their_business(api_client, owner, booking):
    api_client.force_authenticate(owner)

    list_response = api_client.get(BOOKINGS_URL)
    detail_response = api_client.get(booking_url(booking))

    assert listed_ids(list_response) == [booking.id]
    assert detail_response.status_code == 200


@pytest.mark.parametrize("who", ["other_customer", "other_owner"])
def test_strangers_cannot_see_a_booking(api_client, request, booking, who):
    api_client.force_authenticate(request.getfixturevalue(who))

    list_response = api_client.get(BOOKINGS_URL)
    detail_response = api_client.get(booking_url(booking))

    assert list_response.status_code == 200
    assert list_response.data == []
    assert detail_response.status_code == 404


def test_anonymous_cannot_list_bookings(api_client, booking):
    response = api_client.get(BOOKINGS_URL)

    assert response.status_code == 401


def test_owner_sees_only_the_customers_name(api_client, owner, booking):
    api_client.force_authenticate(owner)

    response = api_client.get(booking_url(booking))

    assert response.data["customer_name"] == "Sara Ahmadi"
    assert set(response.data) == {
        "id",
        "time_slot",
        "service_name",
        "business_name",
        "start_time",
        "end_time",
        "customer_name",
        "status",
        "created_at",
        "cancelled_at",
    }


def test_booking_shows_when_and_where(api_client, customer, booking, time_slot):
    api_client.force_authenticate(customer)

    response = api_client.get(booking_url(booking))

    assert response.data["service_name"] == "Haircut"
    assert response.data["business_name"] == "Salon One"
    assert parse_datetime(response.data["start_time"]) == time_slot.start_time


def test_listing_bookings_has_no_n_plus_one_queries(
    api_client, customer, booking, time_slot
):
    api_client.force_authenticate(customer)
    with CaptureQueriesContext(connection) as one_booking:
        api_client.get(BOOKINGS_URL)

    for hours in (1, 2, 3):
        start = time_slot.start_time + timedelta(hours=hours)
        more = TimeSlot.objects.create(
            service=time_slot.service,
            start_time=start,
            end_time=start + time_slot.service.duration,
        )
        book_time_slot(customer, more)
    with CaptureQueriesContext(connection) as four_bookings:
        response = api_client.get(BOOKINGS_URL)

    assert len(response.data) == 4
    assert len(four_bookings) == len(one_booking)
