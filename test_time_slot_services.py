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
