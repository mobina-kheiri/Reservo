"""Database operations shared by services."""

from businesses.models import TimeSlot


def get_time_slot_for_update(time_slot_id):
    """Load and lock a slot; the caller must be inside transaction.atomic()."""
    return TimeSlot.objects.select_for_update().get(pk=time_slot_id)
