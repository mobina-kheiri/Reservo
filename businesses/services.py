from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone

from businesses.exceptions import (
    BookedSlotDeletionError,
    BookedSlotUpdateError,
    BusinessDeletionError,
    ServiceDeletionError,
    SlotCloseNotAllowedError,
    SlotHistoryDeletionError,
    SlotOverlapError,
    SlotReopenNotAllowedError,
    SlotServiceChangeError,
    SlotStartNotFutureError,
)
from businesses.models import BusinessProfile, Service, TimeSlot
from businesses.repositories import get_service_for_update, get_time_slot_for_update


def update_service(service, **changes):
    """Save submitted service fields without overwriting newer values."""
    with transaction.atomic():
        service = get_service_for_update(service.pk)
        for field, value in changes.items():
            setattr(service, field, value)
        if changes:
            service.save(update_fields=list(changes))
    return service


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


def update_time_slot(time_slot, *, service=None, start_time=None):
    """Edit a freshly locked slot; omitted times retain the saved snapshot."""
    with transaction.atomic():
        time_slot = get_time_slot_for_update(time_slot.pk)
        if time_slot.status == TimeSlot.Status.BOOKED:
            raise BookedSlotUpdateError()
        if service is not None and service.pk != time_slot.service_id:
            raise SlotServiceChangeError()
        if start_time is not None:
            if start_time <= timezone.now():
                raise SlotStartNotFutureError()
            end_time = start_time + time_slot.service.duration
            if (
                TimeSlot.objects.filter(
                    service_id=time_slot.service_id,
                    start_time__lt=end_time,
                    end_time__gt=start_time,
                )
                .exclude(pk=time_slot.pk)
                .exists()
            ):
                raise SlotOverlapError()
            time_slot.start_time = start_time
            time_slot.end_time = end_time
            time_slot.save(update_fields=["start_time", "end_time"])
    return time_slot


def delete_time_slot(time_slot):
    """Delete an unbooked slot without history, checking a freshly locked row."""
    with transaction.atomic():
        time_slot = get_time_slot_for_update(time_slot.pk)
        if time_slot.status == TimeSlot.Status.BOOKED:
            raise BookedSlotDeletionError()
        try:
            time_slot.delete()
        except ProtectedError as exc:
            raise SlotHistoryDeletionError() from exc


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


def delete_service(service):
    """Delete slots through their service; roll back the tree on any refusal."""
    try:
        with transaction.atomic():
            service = Service.objects.get(pk=service.pk)
            for slot in service.time_slots.order_by("pk"):
                delete_time_slot(slot)
            service.delete()
    except (BookedSlotDeletionError, SlotHistoryDeletionError, ProtectedError) as exc:
        raise ServiceDeletionError() from exc


def delete_business(business):
    """Delete child services atomically, retaining any protected history."""
    try:
        with transaction.atomic():
            business = BusinessProfile.objects.get(pk=business.pk)
            for service in business.services.order_by("pk"):
                delete_service(service)
            business.delete()
    except (ServiceDeletionError, ProtectedError) as exc:
        raise BusinessDeletionError() from exc
