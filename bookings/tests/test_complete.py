from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from accounts.models import User
from bookings.exceptions import CompletionNotAllowedError, CompletionTooEarlyError
from bookings.models import Booking
from bookings.services import book_time_slot, complete_booking
from businesses.models import TimeSlot

pytestmark = pytest.mark.django_db

BOOKINGS_URL = "/api/v1/bookings/"


def complete_url(booking):
    return f"{BOOKINGS_URL}{booking.id}/complete/"


@pytest.mark.parametrize("status", [Booking.Status.CANCELLED, Booking.Status.COMPLETED])
def test_api_refuses_completion_of_final_booking(
    api_client, owner, ended_booking, status
):
    Booking.objects.filter(pk=ended_booking.pk).update(status=status)
    api_client.force_authenticate(owner)
    response = api_client.post(complete_url(ended_booking))
    assert response.status_code == 400
    assert response.json() == {
        "error": {
            "code": "completion_not_allowed",
            "message": "Only confirmed bookings can be completed.",
        }
    }
    ended_booking.refresh_from_db()
    assert ended_booking.status == status


@pytest.fixture
def ended_booking(customer, service):
    start = timezone.now() - timedelta(hours=1)
    slot = TimeSlot.objects.create(
        service=service, start_time=start, end_time=start + service.duration
    )
    with patch(
        "bookings.services.timezone.now", return_value=start - timedelta(hours=1)
    ):
        return book_time_slot(customer, slot)


# --- the service function ---


def test_complete_changes_the_status_and_keeps_the_slot_booked(ended_booking):
    complete_booking(ended_booking)

    ended_booking.refresh_from_db()
    assert ended_booking.status == Booking.Status.COMPLETED
    assert ended_booking.time_slot.status == TimeSlot.Status.BOOKED


@pytest.mark.parametrize("status", [Booking.Status.CANCELLED, Booking.Status.COMPLETED])
def test_only_confirmed_bookings_can_be_completed(ended_booking, status):
    Booking.objects.filter(pk=ended_booking.pk).update(status=status)
    ended_booking.refresh_from_db()

    with pytest.raises(CompletionNotAllowedError) as error:
        complete_booking(ended_booking)

    assert str(error.value) == "Only confirmed bookings can be completed."
    ended_booking.refresh_from_db()
    assert ended_booking.status == status


def test_cannot_complete_before_the_slot_has_ended(booking):
    with pytest.raises(CompletionTooEarlyError) as error:
        complete_booking(booking)

    assert (
        str(error.value)
        == "A booking can only be completed after its time slot has ended."
    )
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CONFIRMED


@pytest.mark.parametrize("status", [Booking.Status.CANCELLED, Booking.Status.COMPLETED])
def test_stale_booking_cannot_overwrite_final_status(ended_booking, status):
    Booking.objects.filter(pk=ended_booking.pk).update(status=status)

    with pytest.raises(CompletionNotAllowedError, match="Only confirmed bookings"):
        complete_booking(ended_booking)

    ended_booking.refresh_from_db()
    assert ended_booking.status == status


def test_completion_checks_current_slot_end_time(ended_booking):
    # Cache the old, ended slot on the Python object before changing the DB.
    slot = ended_booking.time_slot
    start = timezone.now() + timedelta(days=1)
    TimeSlot.objects.filter(pk=slot.pk).update(
        start_time=start, end_time=start + slot.service.duration
    )

    with pytest.raises(CompletionTooEarlyError, match="after its time slot has ended"):
        complete_booking(ended_booking)

    ended_booking.refresh_from_db()
    assert ended_booking.status == Booking.Status.CONFIRMED


# --- the API ---


def test_owner_can_complete_an_ended_booking(api_client, owner, ended_booking):
    api_client.force_authenticate(owner)

    response = api_client.post(complete_url(ended_booking))

    assert response.status_code == 200
    assert response.data["status"] == "completed"


@pytest.mark.parametrize(
    ("who", "expected_status"),
    [
        ("customer", 403),  # can see the booking, must not complete it
        ("other_customer", 403),  # not a business owner at all
        ("other_owner", 404),  # a business owner, but not this business
        ("anonymous", 401),
    ],
)
def test_only_the_business_owner_can_complete(
    api_client, request, ended_booking, who, expected_status
):
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.post(complete_url(ended_booking))

    assert response.status_code == expected_status
    ended_booking.refresh_from_db()
    assert ended_booking.status == Booking.Status.CONFIRMED


def test_complete_must_be_a_post(api_client, owner, ended_booking):
    api_client.force_authenticate(owner)

    response = api_client.get(complete_url(ended_booking))

    assert response.status_code == 405
    ended_booking.refresh_from_db()
    assert ended_booking.status == Booking.Status.CONFIRMED


def test_api_returns_the_rule_message(api_client, owner, booking):
    api_client.force_authenticate(owner)

    response = api_client.post(complete_url(booking))

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "completion_too_early",
            "message": "A booking can only be completed after its time slot has ended.",
        }
    }


def test_owner_cannot_complete_a_booking_they_only_made_as_a_customer(
    api_client, customer, ended_booking
):
    # Defense in depth: an admin later turned the customer into a business
    # owner. They still see their old booking, but it is not their business.
    customer.role = User.Role.BUSINESS_OWNER
    customer.save()
    api_client.force_authenticate(customer)

    response = api_client.post(complete_url(ended_booking))

    assert response.status_code == 403
    ended_booking.refresh_from_db()
    assert ended_booking.status == Booking.Status.CONFIRMED
