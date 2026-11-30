from django.db import transaction
from django.utils import timezone

from businesses.exceptions import (
    SlotCloseNotAllowedError,
    SlotOverlapError,
    SlotReopenNotAllowedError,
    SlotStartNotFutureError,
)
from businesses.models import TimeSlot
from businesses.repositories import get_time_slot_for_update


def create_time_slot(service, start_time):
    """Create a future, non-overlapping slot with a duration snapshot."""
    with transaction.atomic():
        if start_time <= timezone.now():
            raise SlotStartNotFutureError()
        end_time = start_time + service.duration
        if TimeSlot.objects.filter(
            service=service, start_time__lt=end_time, end_time__gt=start_time
        ).exists():
            raise SlotOverlapError()
        time_slot = TimeSlot.objects.create(
            service=service, start_time=start_time, end_time=end_time
        )
    return time_slot


def close_time_slot(time_slot):
    """Close an available time slot."""
    with transaction.atomic():
        time_slot = get_time_slot_for_update(time_slot.pk)
        if time_slot.status != TimeSlot.Status.AVAILABLE:
            raise SlotCloseNotAllowedError()

        time_slot.status = TimeSlot.Status.CLOSED
        time_slot.save(update_fields=["status"])

    return time_slot


def reopen_time_slot(time_slot):
    """Reopen a closed time slot."""
    with transaction.atomic():
        time_slot = get_time_slot_for_update(time_slot.pk)
        if time_slot.status != TimeSlot.Status.CLOSED:
            raise SlotReopenNotAllowedError()

        time_slot.status = TimeSlot.Status.AVAILABLE
        time_slot.save(update_fields=["status"])

    return time_slot
