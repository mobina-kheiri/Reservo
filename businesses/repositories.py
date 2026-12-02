"""Database operations shared by services."""

from businesses.exceptions import SlotNotFoundError
from businesses.models import BusinessProfile, Service, TimeSlot


def get_time_slot_for_update(time_slot_id):
    """Load and lock a slot; the caller must be inside transaction.atomic()."""
    try:
        return TimeSlot.objects.select_for_update().get(pk=time_slot_id)
    except TimeSlot.DoesNotExist as exc:
        raise SlotNotFoundError() from exc


def get_business_for_update(business_id):
    """Load and lock a business; the caller must be inside transaction.atomic()."""
    return BusinessProfile.objects.select_for_update().get(pk=business_id)


def get_service_for_update(service_id):
    """Load and lock a service; the caller must be inside transaction.atomic()."""
    return Service.objects.select_for_update().get(pk=service_id)
