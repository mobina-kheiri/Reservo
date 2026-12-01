from datetime import timedelta

import pytest
from django.utils import timezone

from businesses.exceptions import SlotOverlapError, SlotStartNotFutureError
from businesses.models import TimeSlot
from businesses.services import create_time_slot

pytestmark = pytest.mark.django_db


def test_create_slot_saves_duration_snapshot(service):
    start = timezone.now() + timedelta(days=3)
    duration = service.duration
    slot = create_time_slot(service, start)
    slot.refresh_from_db()
    assert slot.service_id == service.pk
    assert slot.start_time == start
    assert slot.end_time == start + duration
    assert slot.status == TimeSlot.Status.AVAILABLE
    service.duration += timedelta(minutes=10)
    service.save(update_fields=["duration"])
    slot.refresh_from_db()
    assert slot.end_time == start + duration


@pytest.mark.parametrize("offset", [0, -1])
def test_creation_refuses_non_future_start(service, monkeypatch, offset):
    now = timezone.now()
    monkeypatch.setattr("businesses.services.timezone.now", lambda: now)
    with pytest.raises(SlotStartNotFutureError):
        create_time_slot(service, now + timedelta(seconds=offset))
    assert not TimeSlot.objects.exists()


@pytest.mark.parametrize("offset", [-15, 0, 15])
def test_creation_refuses_overlap(time_slot, offset):
    with pytest.raises(SlotOverlapError):
        create_time_slot(
            time_slot.service, time_slot.start_time + timedelta(minutes=offset)
        )
    assert TimeSlot.objects.count() == 1


@pytest.mark.parametrize("side", ["before", "after"])
def test_creation_allows_touching_boundaries(time_slot, side):
    start = (
        time_slot.start_time - time_slot.service.duration
        if side == "before"
        else time_slot.end_time
    )
    create_time_slot(time_slot.service, start)
    assert TimeSlot.objects.count() == 2


@pytest.mark.parametrize("status", ["available", "closed"])
def test_update_moves_slot_using_current_duration(time_slot, status):
    from businesses.services import update_time_slot

    service = time_slot.service
    service.duration = timedelta(minutes=45)
    service.save(update_fields=["duration"])
    TimeSlot.objects.filter(pk=time_slot.pk).update(status=status)
    start = time_slot.start_time + timedelta(hours=2)
    updated = update_time_slot(time_slot, start_time=start)
    updated.refresh_from_db()
    assert updated.start_time == start
    assert updated.end_time == start + timedelta(minutes=45)
    assert updated.status == status


def test_omitted_start_retains_snapshot(api_client, owner, time_slot):
    original = (time_slot.start_time, time_slot.end_time)
    service = time_slot.service
    service.duration = timedelta(minutes=45)
    service.save(update_fields=["duration"])
    api_client.force_authenticate(owner)
    response = api_client.patch(
        f"/api/v1/time-slots/{time_slot.pk}/", {}, format="json"
    )
    assert response.status_code == 200
    time_slot.refresh_from_db()
    assert (time_slot.start_time, time_slot.end_time) == original


def test_update_refuses_stale_available_slot(customer, time_slot):
    from bookings.services import book_time_slot
    from businesses.exceptions import BookedSlotUpdateError
    from businesses.services import update_time_slot

    original = (time_slot.start_time, time_slot.end_time)
    book_time_slot(customer, time_slot)
    with pytest.raises(BookedSlotUpdateError):
        update_time_slot(
            time_slot, start_time=time_slot.start_time + timedelta(hours=2)
        )
    time_slot.refresh_from_db()
    assert time_slot.status == "booked"
    assert (time_slot.start_time, time_slot.end_time) == original


def test_update_refuses_service_change_directly(time_slot, business):
    from businesses.exceptions import SlotServiceChangeError
    from businesses.models import Service
    from businesses.services import update_time_slot

    other = Service.objects.create(
        business=business, name="Other", duration=timedelta(minutes=20), price=10
    )
    original = time_slot.service_id
    with pytest.raises(SlotServiceChangeError):
        update_time_slot(time_slot, service=other)
    time_slot.refresh_from_db()
    assert time_slot.service_id == original


def test_update_refuses_past_start(time_slot):
    from businesses.services import update_time_slot

    original = time_slot.start_time
    with pytest.raises(SlotStartNotFutureError):
        update_time_slot(time_slot, start_time=timezone.now() - timedelta(seconds=1))
    time_slot.refresh_from_db()
    assert time_slot.start_time == original


def test_update_refuses_overlap_without_changing_times(time_slot):
    from businesses.services import update_time_slot

    second = create_time_slot(
        time_slot.service, time_slot.end_time + timedelta(hours=1)
    )
    original = (second.start_time, second.end_time)
    with pytest.raises(SlotOverlapError):
        update_time_slot(
            second, start_time=time_slot.start_time + timedelta(minutes=10)
        )
    second.refresh_from_db()
    assert (second.start_time, second.end_time) == original


@pytest.mark.parametrize("status", ["available", "closed"])
def test_delete_unbooked_slot_without_history(time_slot, status):
    from businesses.services import delete_time_slot

    TimeSlot.objects.filter(pk=time_slot.pk).update(status=status)
    slot_id = time_slot.pk
    delete_time_slot(time_slot)
    assert not TimeSlot.objects.filter(pk=slot_id).exists()


def test_delete_refuses_freshly_booked_slot(customer, time_slot):
    from bookings.services import book_time_slot
    from businesses.exceptions import BookedSlotDeletionError
    from businesses.services import delete_time_slot

    booking = book_time_slot(customer, time_slot)
    # The caller still holds its old available object.
    with pytest.raises(BookedSlotDeletionError):
        delete_time_slot(time_slot)
    booking.refresh_from_db()
    assert booking.status == "confirmed"
    time_slot.refresh_from_db()
    assert time_slot.status == "booked"


def test_delete_preserves_cancelled_booking_history(customer, time_slot):
    from django.db.models import ProtectedError

    from bookings.services import book_time_slot, cancel_booking
    from businesses.exceptions import SlotHistoryDeletionError
    from businesses.services import delete_time_slot

    booking = book_time_slot(customer, time_slot)
    cancel_booking(booking, customer)
    with pytest.raises(SlotHistoryDeletionError) as error:
        delete_time_slot(time_slot)
    assert isinstance(error.value.__cause__, ProtectedError)
    booking.refresh_from_db()
    assert booking.status == "cancelled"
    assert TimeSlot.objects.filter(pk=time_slot.pk).exists()


def test_delete_rolls_back_unexpected_failure(time_slot, monkeypatch):
    from businesses.services import delete_time_slot

    original_delete = TimeSlot.delete
    slot_id = time_slot.pk

    def broken_delete(self, *args, **kwargs):
        original_delete(self, *args, **kwargs)
        raise RuntimeError("unexpected failure")

    monkeypatch.setattr(TimeSlot, "delete", broken_delete)
    with pytest.raises(RuntimeError, match="unexpected failure"):
        delete_time_slot(time_slot)
    assert TimeSlot.objects.filter(pk=slot_id).exists()


@pytest.mark.parametrize("operation", ["book", "edit", "delete", "close", "reopen"])
def test_deleted_slot_raises_plain_not_found_error(customer, time_slot, operation):
    from bookings.models import Booking
    from bookings.services import book_time_slot
    from businesses.exceptions import SlotNotFoundError
    from businesses.services import (
        close_time_slot,
        delete_time_slot,
        reopen_time_slot,
        update_time_slot,
    )

    TimeSlot.objects.filter(pk=time_slot.pk).delete()
    operations = {
        "book": lambda: book_time_slot(customer, time_slot),
        "edit": lambda: update_time_slot(time_slot, start_time=time_slot.start_time),
        "delete": lambda: delete_time_slot(time_slot),
        "close": lambda: close_time_slot(time_slot),
        "reopen": lambda: reopen_time_slot(time_slot),
    }
    with pytest.raises(SlotNotFoundError) as error:
        operations[operation]()
    assert isinstance(error.value.__cause__, TimeSlot.DoesNotExist)
    assert not Booking.objects.exists()
