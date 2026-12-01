from datetime import timedelta

import pytest
from django.utils import timezone

from bookings.models import Booking
from businesses.models import TimeSlot

pytestmark = pytest.mark.django_db

BOOKINGS_URL = "/api/v1/bookings/"


def test_customer_can_book_a_free_time_slot(api_client, customer, time_slot):
    api_client.force_authenticate(customer)

    response = api_client.post(BOOKINGS_URL, {"time_slot": time_slot.id}, format="json")

    assert response.status_code == 201
    assert response.data["status"] == "confirmed"
    booking = Booking.objects.get(pk=response.data["id"])
    assert booking.customer == customer
    time_slot.refresh_from_db()
    assert time_slot.status == TimeSlot.Status.BOOKED


def test_slot_booked_after_validation_returns_business_error(
    api_client, customer, time_slot, monkeypatch
):
    from bookings.serializers import BookingSerializer

    original_create = BookingSerializer.create

    def create_after_another_booking(self, validated_data):
        from bookings.services import book_time_slot

        book_time_slot(customer, time_slot)
        return original_create(self, validated_data)

    monkeypatch.setattr(BookingSerializer, "create", create_after_another_booking)
    api_client.force_authenticate(customer)
    response = api_client.post(BOOKINGS_URL, {"time_slot": time_slot.pk}, format="json")

    assert response.status_code == 400
    assert response.json() == {
        "error": {
            "code": "slot_unavailable",
            "message": "This time slot is not available.",
        }
    }
    assert Booking.objects.count() == 1


def test_database_double_booking_returns_specific_business_error(
    api_client, customer, time_slot
):
    from bookings.services import book_time_slot

    book_time_slot(customer, time_slot)
    # Simulate inconsistent slot status: validation passes, the constraint refuses.
    TimeSlot.objects.filter(pk=time_slot.pk).update(status=TimeSlot.Status.AVAILABLE)
    api_client.force_authenticate(customer)
    response = api_client.post(BOOKINGS_URL, {"time_slot": time_slot.pk}, format="json")

    assert response.status_code == 400
    assert response.json() == {
        "error": {
            "code": "slot_already_booked",
            "message": "This time slot is already booked.",
        }
    }
    assert Booking.objects.count() == 1


@pytest.mark.parametrize(
    "change,code,message",
    [
        ("started", "slot_started", "This time slot has already started."),
        ("inactive", "service_inactive", "This service is not available."),
    ],
)
def test_slot_changes_after_validation_return_business_errors(
    api_client, customer, time_slot, monkeypatch, change, code, message
):
    from bookings.serializers import BookingSerializer
    from businesses.models import Service

    original_create = BookingSerializer.create

    def create_after_change(self, validated_data):
        if change == "started":
            start = timezone.now() - timedelta(hours=1)
            TimeSlot.objects.filter(pk=time_slot.pk).update(
                start_time=start, end_time=start + time_slot.service.duration
            )
        else:
            Service.objects.filter(pk=time_slot.service_id).update(is_active=False)
        return original_create(self, validated_data)

    monkeypatch.setattr(BookingSerializer, "create", create_after_change)
    api_client.force_authenticate(customer)
    response = api_client.post(BOOKINGS_URL, {"time_slot": time_slot.pk}, format="json")

    assert response.status_code == 400
    assert response.json() == {"error": {"code": code, "message": message}}
    assert not Booking.objects.exists()
    time_slot.refresh_from_db()
    assert time_slot.status == TimeSlot.Status.AVAILABLE


@pytest.mark.parametrize(
    ("who", "expected_status"),
    [("anonymous", 401), ("owner", 403), ("other_owner", 403)],
)
def test_only_customers_can_book(api_client, request, time_slot, who, expected_status):
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.post(BOOKINGS_URL, {"time_slot": time_slot.id}, format="json")

    assert response.status_code == expected_status
    assert not Booking.objects.exists()


def test_cannot_book_an_already_booked_time_slot(
    api_client, customer, booked_time_slot
):
    api_client.force_authenticate(customer)

    response = api_client.post(
        BOOKINGS_URL, {"time_slot": booked_time_slot.id}, format="json"
    )

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {"time_slot": ["This time slot is already booked."]},
        }
    }
    assert not Booking.objects.exists()


def test_cannot_book_a_time_slot_that_has_started(api_client, customer, service):
    start = timezone.now() - timedelta(hours=1)
    past_slot = TimeSlot.objects.create(
        service=service, start_time=start, end_time=start + service.duration
    )
    api_client.force_authenticate(customer)

    response = api_client.post(BOOKINGS_URL, {"time_slot": past_slot.id}, format="json")

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {"time_slot": ["This time slot has already started."]},
        }
    }
    assert not Booking.objects.exists()


def test_cannot_book_a_time_slot_of_an_inactive_service(
    api_client, customer, inactive_service, time_slot
):
    # Hidden like a closed slot (D4), so booking it says "does not exist".
    # validate_time_slot() still checks is_active as a second layer
    api_client.force_authenticate(customer)

    response = api_client.post(BOOKINGS_URL, {"time_slot": time_slot.id}, format="json")

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {
                "time_slot": [f'Invalid pk "{time_slot.id}" - object does not exist.']
            },
        }
    }
    assert not Booking.objects.exists()


def test_client_cannot_choose_status_or_customer(
    api_client, customer, other_owner, time_slot
):
    api_client.force_authenticate(customer)

    response = api_client.post(
        BOOKINGS_URL,
        {"time_slot": time_slot.id, "status": "completed", "customer": other_owner.id},
        format="json",
    )

    assert response.status_code == 201
    booking = Booking.objects.get(pk=response.data["id"])
    assert booking.status == Booking.Status.CONFIRMED
    assert booking.customer == customer


def test_cannot_book_a_closed_time_slot(api_client, customer, closed_time_slot):
    api_client.force_authenticate(customer)

    response = api_client.post(
        BOOKINGS_URL, {"time_slot": closed_time_slot.id}, format="json"
    )

    assert response.status_code == 400
    # A closed slot "does not exist" for customers (same as the 404 above)
    assert response.data == {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {
                "time_slot": [
                    f'Invalid pk "{closed_time_slot.id}" - object does not exist.'
                ]
            },
        }
    }
    assert not Booking.objects.exists()


def test_slot_deleted_after_validation_returns_404(
    api_client, customer, time_slot, monkeypatch
):
    from bookings.serializers import BookingSerializer
    from businesses.services import delete_time_slot

    original_create = BookingSerializer.create

    def create_after_deletion(self, validated_data):
        delete_time_slot(time_slot)
        return original_create(self, validated_data)

    monkeypatch.setattr(BookingSerializer, "create", create_after_deletion)
    api_client.force_authenticate(customer)
    response = api_client.post(BOOKINGS_URL, {"time_slot": time_slot.pk}, format="json")
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "slot_not_found", "message": "This time slot does not exist."}
    }
    assert not Booking.objects.exists()
