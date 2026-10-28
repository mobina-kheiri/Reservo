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

    # The locked re-read sees "booked" and stops before the database has to
    assert error.value.detail == ["This time slot is not available."]
    assert Booking.objects.count() == 1


def test_constraint_still_catches_a_double_booking_on_drifted_data(customer, time_slot):
    # Drift: an active booking exists, but the slot wrongly says "available".
    # The status check passes, so only the database constraint can refuse it.
    book_time_slot(customer, time_slot)
    TimeSlot.objects.filter(pk=time_slot.pk).update(status=TimeSlot.Status.AVAILABLE)

    with pytest.raises(ValidationError) as error:
        book_time_slot(customer, time_slot)

    assert error.value.detail == ["This time slot is already booked."]
    assert Booking.objects.count() == 1


def test_nothing_is_saved_if_updating_the_time_slot_fails(
    customer, time_slot, monkeypatch
):
    def broken_save(*args, **kwargs):
        raise RuntimeError("database went away")

    # Patch the class: book_time_slot() loads its own (locked) slot object
    monkeypatch.setattr(TimeSlot, "save", broken_save)

    with pytest.raises(RuntimeError):
        book_time_slot(customer, time_slot)

    assert not Booking.objects.exists()


@pytest.mark.parametrize("slot_fixture", ["closed_time_slot", "booked_time_slot"])
def test_only_an_available_time_slot_can_be_booked(customer, request, slot_fixture):
    # Any caller (API, admin, shell) gets this rule, not only the serializer
    time_slot = request.getfixturevalue(slot_fixture)

    with pytest.raises(ValidationError) as error:
        book_time_slot(customer, time_slot)

    assert error.value.detail == ["This time slot is not available."]
    assert not Booking.objects.exists()
