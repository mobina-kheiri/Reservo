from django.db import transaction
from rest_framework.exceptions import ValidationError

from businesses.models import TimeSlot


def close_time_slot(time_slot):
    """Close an available time slot."""
    with transaction.atomic():
        time_slot = TimeSlot.objects.select_for_update().get(pk=time_slot.pk)
        if time_slot.status != TimeSlot.Status.AVAILABLE:
            raise ValidationError("Only available time slots can be closed.")

        time_slot.status = TimeSlot.Status.CLOSED
        time_slot.save(update_fields=["status"])

    return time_slot


def reopen_time_slot(time_slot):
    """Reopen a closed time slot."""
    with transaction.atomic():
        time_slot = TimeSlot.objects.select_for_update().get(pk=time_slot.pk)
        if time_slot.status != TimeSlot.Status.CLOSED:
            raise ValidationError("Only closed time slots can be reopened.")

        time_slot.status = TimeSlot.Status.AVAILABLE
        time_slot.save(update_fields=["status"])

    return time_slot
