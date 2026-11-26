from datetime import timedelta
from unittest.mock import patch

import pytest
from django.urls import reverse
from django.utils import timezone

from bookings.models import Booking
from bookings.services import book_time_slot
from businesses.models import TimeSlot

pytestmark = pytest.mark.django_db

CHANGELIST_URL = reverse("admin:bookings_booking_changelist")


@pytest.fixture
def staff_client(client, staff_user):
    client.force_login(staff_user)
    return client


def run_action(staff_client, action, bookings):
    return staff_client.post(
        CHANGELIST_URL,
        {"action": action, "_selected_action": [b.id for b in bookings]},
        follow=True,
    )


@pytest.mark.parametrize(
    "action,message",
    [
        ("cancel_selected", "Only confirmed bookings can be cancelled."),
        ("complete_selected", "Only confirmed bookings can be completed."),
    ],
)
def test_admin_reports_final_booking_error(staff_client, booking, action, message):
    Booking.objects.filter(pk=booking.pk).update(status=Booking.Status.CANCELLED)
    response = run_action(staff_client, action, [booking])
    assert response.status_code == 200
    assert f"1 skipped. #{booking.pk}: {message}" in response.content.decode()
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CANCELLED


def test_staff_can_see_bookings_but_not_edit_them(staff_client, booking):
    change_url = reverse("admin:bookings_booking_change", args=[booking.id])

    list_response = staff_client.get(CHANGELIST_URL)
    detail_response = staff_client.get(change_url)

    assert list_response.status_code == 200
    assert detail_response.status_code == 200
    # Read-only page: no save buttons, no add/delete links
    assert b'name="_save"' not in detail_response.content
    assert reverse("admin:bookings_booking_add").encode() not in list_response.content


def test_staff_cannot_edit_a_booking_by_posting_the_form(staff_client, booking):
    change_url = reverse("admin:bookings_booking_change", args=[booking.id])

    response = staff_client.post(change_url, {"status": "cancelled"})

    assert response.status_code == 403
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CONFIRMED


def test_cancel_action_uses_the_service(staff_client, staff_user, booking):
    response = run_action(staff_client, "cancel_selected", [booking])

    assert "1 booking(s) cancelled." in response.content.decode()
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CANCELLED
    assert booking.cancelled_by == staff_user
    assert booking.time_slot.status == TimeSlot.Status.AVAILABLE


def test_cancel_action_skips_bookings_that_break_a_rule(
    staff_client, customer, service, booking
):
    start = timezone.now() - timedelta(minutes=10)
    started_slot = TimeSlot.objects.create(
        service=service, start_time=start, end_time=start + service.duration
    )
    with patch(
        "bookings.services.timezone.now", return_value=start - timedelta(hours=1)
    ):
        started = book_time_slot(customer, started_slot)

    response = run_action(staff_client, "cancel_selected", [booking, started])

    content = response.content.decode()
    assert "1 booking(s) cancelled." in content
    assert f"1 skipped. #{started.id}: A booking cannot be cancelled" in content
    started.refresh_from_db()
    assert started.status == Booking.Status.CONFIRMED


def test_complete_action_uses_the_service(staff_client, customer, service):
    start = timezone.now() - timedelta(hours=2)
    ended_slot = TimeSlot.objects.create(
        service=service, start_time=start, end_time=start + service.duration
    )
    with patch(
        "bookings.services.timezone.now", return_value=start - timedelta(hours=1)
    ):
        ended = book_time_slot(customer, ended_slot)

    response = run_action(staff_client, "complete_selected", [ended])

    assert "1 booking(s) completed." in response.content.decode()
    ended.refresh_from_db()
    assert ended.status == Booking.Status.COMPLETED
    assert ended.time_slot.status == TimeSlot.Status.BOOKED


def test_complete_action_skips_bookings_that_break_a_rule(staff_client, booking):
    # `booking` is in the future, so its slot has not ended yet
    response = run_action(staff_client, "complete_selected", [booking])

    content = response.content.decode()
    assert "0 booking(s) completed." in content
    assert f"1 skipped. #{booking.id}: A booking can only be completed" in content
    booking.refresh_from_db()
    assert booking.status == Booking.Status.CONFIRMED
