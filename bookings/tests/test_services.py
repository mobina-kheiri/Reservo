import pytest
from rest_framework.exceptions import ValidationError

from bookings.models import Booking
from bookings.services import book_time_slot
from businesses.models import TimeSlot

pytestmark = pytest.mark.django_db


def test_booking_marks_the_time_slot_as_booked(customer, time_slot):
    booking = book_time_slot(customer, time_slot)

    assert booking.customer == customer
    assert booking.status == Booking.Status.CONFIRMED
    time_slot.refresh_from_db()
    assert time_slot.status == TimeSlot.Status.BOOKED


def test_double_booking_gives_a_clean_error(customer, time_slot):
    book_time_slot(customer, time_slot)

    with pytest.raises(ValidationError) as error:
        book_time_slot(customer, time_slot)

    assert error.value.detail == ["This time slot is already booked."]
    assert Booking.objects.count() == 1


def test_nothing_is_saved_if_updating_the_time_slot_fails(
    customer, time_slot, monkeypatch
):
    def broken_save(*args, **kwargs):
        raise RuntimeError("database went away")

    monkeypatch.setattr(time_slot, "save", broken_save)

    with pytest.raises(RuntimeError):
        book_time_slot(customer, time_slot)

    assert not Booking.objects.exists()
