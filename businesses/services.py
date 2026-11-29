from django.db import transaction

from businesses.exceptions import SlotCloseNotAllowedError, SlotReopenNotAllowedError
from businesses.models import TimeSlot
from businesses.repositories import get_time_slot_for_update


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
