from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from bookings.exceptions import CancellationNotAllowedError, CancellationTooLateError
from bookings.models import Booking
from bookings.services import book_time_slot, cancel_booking
from businesses.models import TimeSlot

pytestmark = pytest.mark.django_db

BOOKINGS_URL = "/api/v1/bookings/"


def cancel_url(booking):
    return f"{BOOKINGS_URL}{booking.id}/cancel/"


@pytest.mark.parametrize("status", [Booking.Status.CANCELLED, Booking.Status.COMPLETED])
def test_api_refuses_cancellation_of_final_booking(
    api_client, customer, booking, status
):
    Booking.objects.filter(pk=booking.pk).update(status=status)
    api_client.force_authenticate(customer)
    response = api_client.post(cancel_url(booking))
    assert response.status_code == 400
    assert response.json() == {
        "error": {
            "code": "cancellation_not_allowed",
            "message": "Only confirmed bookings can be cancelled.",
        }
    }
    booking.refresh_from_db()
    assert booking.status == status


@pytest.fixture
def started_booking(customer, service):
    start = timezone.now() - timedelta(minutes=10)
    slot = TimeSlot.objects.create(
        service=service, start_time=start, end_time=start + service.duration
    )
    with patch(
        "bookings.services.timezone.now", return_value=start - timedelta(hours=1)
    ):
        return book_time_slot(customer, slot)


# --- the service function ---


def test_cancel_updates_the_booking_and_frees_the_slot(customer, booking):
    cancel_booking(booking, customer)

    booking.refresh_from_db()
    assert booking.status == Booking.Status.CANCELLED
    assert booking.cancelled_at is not None
    assert booking.cancelled_by == customer
    assert booking.time_slot.status == TimeSlot.Status.AVAILABLE


@pytest.mark.parametrize("status", [Booking.Status.CANCELLED, Booking.Status.COMPLETED])
def test_only_confirmed_bookings_can_be_cancelled(customer, booking, status):
    Booking.objects.filter(pk=booking.pk).update(status=status)
    booking.refresh_from_db()

    with pytest.raises(CancellationNotAllowedError) as error:
        cancel_booking(booking, customer)

    assert str(error.value) == "Only confirmed bookings can be cancelled."
    booking.refresh_from_db()
    assert booking.status == status
    assert booking.cancelled_by is None


def test_cannot_cancel_after_the_slot_has_started(customer, started_booking):
    with pytest.raises(CancellationTooLateError) as error:
        cancel_booking(started_booking, customer)

    assert (
        str(error.value)
        == "A booking cannot be cancelled after its time slot has started."
    )
    started_booking.refresh_from_db()
    assert started_booking.status == Booking.Status.CONFIRMED


def test_nothing_changes_if_freeing_the_slot_fails(customer, booking, monkeypatch):
    def broken_save(*args, **kwargs):
        raise RuntimeError("database went away")

    # The service reloads the slot, so patch the model, not an old instance.
    monkeypatch.setattr(TimeSlot, "save", broken_save)

    with pytest.raises(RuntimeError):
        cancel_booking(booking, customer)

    # The caller's old instance is no longer changed by the service.
    assert booking.status == Booking.Status.CONFIRMED
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CONFIRMED
    assert booking.cancelled_at is None


# --- the API ---


@pytest.mark.parametrize(
    ("who", "shown_as"), [("customer", "customer"), ("owner", "business")]
)
def test_customer_or_owner_can_cancel(api_client, request, booking, who, shown_as):
    user = request.getfixturevalue(who)
    api_client.force_authenticate(user)

    response = api_client.post(cancel_url(booking))

    assert response.status_code == 200
    assert response.data["status"] == "cancelled"
    assert response.data["cancelled_by"] == shown_as
    booking.refresh_from_db()
    assert booking.cancelled_by == user


def test_cancelled_by_is_null_while_the_booking_is_active(
    api_client, customer, booking
):
    api_client.force_authenticate(customer)

    response = api_client.get(f"{BOOKINGS_URL}{booking.id}/")

    assert response.data["cancelled_by"] is None


def test_cancelled_by_is_null_when_nobody_is_recorded(api_client, customer, booking):
    # e.g. data changed outside cancel_booking(): we say "unknown", not guess
    Booking.objects.filter(pk=booking.pk).update(status=Booking.Status.CANCELLED)
    api_client.force_authenticate(customer)

    response = api_client.get(f"{BOOKINGS_URL}{booking.id}/")

    assert response.data["status"] == "cancelled"
    assert response.data["cancelled_by"] is None


@pytest.mark.parametrize("who", ["other_customer", "other_owner"])
def test_strangers_cannot_cancel(api_client, request, booking, who):
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.post(cancel_url(booking))

    assert response.status_code == 404
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CONFIRMED


def test_anonymous_cannot_cancel(api_client, booking):
    response = api_client.post(cancel_url(booking))

    assert response.status_code == 401


def test_cancel_must_be_a_post(api_client, customer, booking):
    api_client.force_authenticate(customer)

    response = api_client.get(cancel_url(booking))

    assert response.status_code == 405
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CONFIRMED


def test_api_returns_the_rule_message(api_client, customer, started_booking):
    api_client.force_authenticate(customer)

    response = api_client.post(cancel_url(started_booking))

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "cancellation_too_late",
            "message": "A booking cannot be cancelled after its time slot has started.",
        }
    }


def test_slot_can_be_booked_again_after_cancel(
    api_client, customer, other_customer, booking, time_slot
):
    api_client.force_authenticate(customer)
    api_client.post(cancel_url(booking))
    api_client.force_authenticate(other_customer)

    response = api_client.post(BOOKINGS_URL, {"time_slot": time_slot.id}, format="json")

    assert response.status_code == 201
    assert Booking.objects.filter(time_slot=time_slot).count() == 2


def test_staff_cancellation_is_shown_as_platform(
    api_client, customer, booking, staff_user
):
    cancel_booking(booking, staff_user)
    api_client.force_authenticate(customer)

    response = api_client.get(f"{BOOKINGS_URL}{booking.id}/")

    # Not "business": the salon did not cancel, the platform did
    assert response.data["cancelled_by"] == "platform"


def test_stale_cancellation_cannot_free_a_rebooked_slot(customer, booking):
    stale = Booking.objects.get(pk=booking.pk)
    cancel_booking(booking, customer)
    new_booking = book_time_slot(customer, booking.time_slot)

    with pytest.raises(CancellationNotAllowedError, match="Only confirmed bookings"):
        cancel_booking(stale, customer)

    new_booking.refresh_from_db()
    assert new_booking.status == Booking.Status.CONFIRMED
    assert (
        TimeSlot.objects.get(pk=booking.time_slot_id).status == TimeSlot.Status.BOOKED
    )
