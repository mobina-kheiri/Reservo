import pytest
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from bookings.models import Booking
from businesses.models import TimeSlot

pytestmark = pytest.mark.django_db

CONSTRAINT = "unique_active_booking_per_time_slot"


def test_new_booking_is_confirmed(customer, time_slot):
    booking = Booking.objects.create(customer=customer, time_slot=time_slot)

    assert booking.status == Booking.Status.CONFIRMED
    assert booking.created_at is not None
    assert booking.cancelled_at is None
    assert booking.cancelled_by is None


def test_second_active_booking_for_the_same_slot_is_refused(customer, time_slot):
    Booking.objects.create(customer=customer, time_slot=time_slot)

    with pytest.raises(IntegrityError, match=CONSTRAINT), transaction.atomic():
        Booking.objects.create(customer=customer, time_slot=time_slot)

    assert Booking.objects.count() == 1


def test_slot_can_be_booked_again_after_a_cancellation(customer, time_slot):
    Booking.objects.create(
        customer=customer, time_slot=time_slot, status=Booking.Status.CANCELLED
    )

    Booking.objects.create(customer=customer, time_slot=time_slot)

    assert Booking.objects.filter(time_slot=time_slot).count() == 2


def test_completed_booking_still_holds_the_slot(customer, time_slot):
    Booking.objects.create(
        customer=customer, time_slot=time_slot, status=Booking.Status.COMPLETED
    )

    with pytest.raises(IntegrityError, match=CONSTRAINT), transaction.atomic():
        Booking.objects.create(customer=customer, time_slot=time_slot)

    assert Booking.objects.count() == 1


def test_slot_with_a_booking_cannot_be_deleted(customer, time_slot):
    Booking.objects.create(
        customer=customer, time_slot=time_slot, status=Booking.Status.CANCELLED
    )

    with pytest.raises(ProtectedError):
        time_slot.delete()

    assert TimeSlot.objects.filter(pk=time_slot.pk).exists()
