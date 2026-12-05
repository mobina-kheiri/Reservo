from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from time import monotonic, sleep

import pytest
from django.db import connection, transaction
from django.utils import timezone

from bookings.exceptions import CancellationNotAllowedError, CompletionNotAllowedError
from businesses.exceptions import SlotCloseNotAllowedError, SlotReopenNotAllowedError
from businesses.models import TimeSlot
from businesses.services import close_time_slot, reopen_time_slot

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize(
    "operation,initial", [(close_time_slot, "available"), (reopen_time_slot, "closed")]
)
def test_stale_slot_cannot_overwrite_new_status(time_slot, operation, initial):
    TimeSlot.objects.filter(pk=time_slot.pk).update(status=initial)
    stale = TimeSlot.objects.get(pk=time_slot.pk)
    TimeSlot.objects.filter(pk=time_slot.pk).update(status="booked")
    with pytest.raises(
        SlotCloseNotAllowedError
        if operation == close_time_slot
        else SlotReopenNotAllowedError
    ):
        operation(stale)
    time_slot.refresh_from_db()
    assert time_slot.status == "booked"


@pytest.mark.parametrize(
    "operation,initial", [(close_time_slot, "available"), (reopen_time_slot, "closed")]
)
def test_operation_waits_then_checks_current_status(time_slot, operation, initial):
    TimeSlot.objects.filter(pk=time_slot.pk).update(status=initial)
    ready = Event()
    worker_pid = []

    def worker():
        try:
            stale = TimeSlot.objects.get(pk=time_slot.pk)
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
                cursor.execute("SELECT pg_backend_pid()")
                worker_pid.append(cursor.fetchone()[0])
            ready.set()
            with pytest.raises(
                SlotCloseNotAllowedError
                if operation == close_time_slot
                else SlotReopenNotAllowedError
            ):
                operation(stale)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            TimeSlot.objects.select_for_update().get(pk=time_slot.pk)
            future = pool.submit(worker)
            assert ready.wait(5)
            deadline = monotonic() + 3
            while True:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT cardinality(pg_blocking_pids(%s))", [worker_pid[0]]
                    )
                    blocked = cursor.fetchone()[0] > 0
                if blocked or future.done() or monotonic() >= deadline:
                    break
                sleep(0.01)
            assert blocked
            TimeSlot.objects.filter(pk=time_slot.pk).update(status="booked")
        future.result(timeout=6)
    time_slot.refresh_from_db()
    assert time_slot.status == "booked"


@pytest.mark.parametrize("held_row", ["slot", "booking"])
@pytest.mark.parametrize("operation", ["cancel", "complete"])
def test_booking_transition_waits_for_both_rows(
    customer, time_slot, held_row, operation
):
    from bookings.models import Booking
    from bookings.services import book_time_slot, cancel_booking, complete_booking

    booking = book_time_slot(customer, time_slot)
    if operation == "complete":
        start = timezone.now() - timedelta(days=1)
        time_slot.start_time = start
        time_slot.end_time = start + time_slot.service.duration
        time_slot.save(update_fields=["start_time", "end_time"])

    ready = Event()
    worker_pid = []

    def worker():
        try:
            stale = Booking.objects.get(pk=booking.pk)
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
                cursor.execute("SELECT pg_backend_pid()")
                worker_pid.append(cursor.fetchone()[0])
            ready.set()
            expected_error = (
                CancellationNotAllowedError
                if operation == "cancel"
                else CompletionNotAllowedError
            )
            with pytest.raises(expected_error, match="Only confirmed bookings"):
                if operation == "cancel":
                    cancel_booking(stale, customer)
                else:
                    complete_booking(stale)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            if held_row == "slot":
                TimeSlot.objects.select_for_update().get(pk=time_slot.pk)
            else:
                Booking.objects.select_for_update().get(pk=booking.pk)
            future = pool.submit(worker)
            assert ready.wait(5)
            deadline = monotonic() + 3
            while True:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT cardinality(pg_blocking_pids(%s))", [worker_pid[0]]
                    )
                    blocked = cursor.fetchone()[0] > 0
                if blocked or future.done() or monotonic() >= deadline:
                    break
                sleep(0.01)
            assert blocked
            final_status = "cancelled" if operation == "cancel" else "completed"
            Booking.objects.filter(pk=booking.pk).update(status=final_status)
        future.result(timeout=6)
    booking.refresh_from_db()
    assert booking.status == final_status
    # A rejected duplicate transition must leave the slot unchanged.
    time_slot.refresh_from_db()
    assert time_slot.status == "booked"


@pytest.mark.parametrize(
    "operation", ["edit", "delete", "service_delete", "business_delete"]
)
def test_slot_change_waits_for_booking_then_refuses(customer, time_slot, operation):
    from bookings.services import book_time_slot
    from businesses.exceptions import (
        BookedSlotDeletionError,
        BookedSlotUpdateError,
        BusinessDeletionError,
        ServiceDeletionError,
    )
    from businesses.services import (
        delete_business,
        delete_service,
        delete_time_slot,
        update_time_slot,
    )

    ready = Event()
    worker_pid = []
    original = (time_slot.start_time, time_slot.end_time)

    def worker():
        try:
            stale = TimeSlot.objects.get(pk=time_slot.pk)
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
                cursor.execute("SELECT pg_backend_pid()")
                worker_pid.append(cursor.fetchone()[0])
            ready.set()
            expected = {
                "edit": BookedSlotUpdateError,
                "delete": BookedSlotDeletionError,
                "service_delete": ServiceDeletionError,
                "business_delete": BusinessDeletionError,
            }[operation]
            with pytest.raises(expected):
                if operation == "edit":
                    update_time_slot(
                        stale, start_time=stale.start_time + timedelta(hours=2)
                    )
                elif operation == "delete":
                    delete_time_slot(stale)
                elif operation == "service_delete":
                    delete_service(stale.service)
                else:
                    delete_business(stale.service.business)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            TimeSlot.objects.select_for_update().get(pk=time_slot.pk)
            future = pool.submit(worker)
            assert ready.wait(5)
            deadline = monotonic() + 3
            while True:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT cardinality(pg_blocking_pids(%s))", [worker_pid[0]]
                    )
                    blocked = cursor.fetchone()[0] > 0
                if blocked or future.done() or monotonic() >= deadline:
                    break
                sleep(0.01)
            assert blocked
            booking = book_time_slot(customer, time_slot)
        future.result(timeout=6)
    booking.refresh_from_db()
    time_slot.refresh_from_db()
    assert booking.status == "confirmed"
    assert time_slot.status == "booked"
    assert (time_slot.start_time, time_slot.end_time) == original


def test_booking_waits_for_deletion_then_reports_missing_slot(customer, time_slot):
    from bookings.models import Booking
    from bookings.services import book_time_slot
    from businesses.exceptions import SlotNotFoundError
    from businesses.services import delete_time_slot

    ready = Event()
    worker_pid = []

    def worker():
        try:
            stale = TimeSlot.objects.get(pk=time_slot.pk)
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
                cursor.execute("SELECT pg_backend_pid()")
                worker_pid.append(cursor.fetchone()[0])
            ready.set()
            with pytest.raises(SlotNotFoundError):
                book_time_slot(customer, stale)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            TimeSlot.objects.select_for_update().get(pk=time_slot.pk)
            future = pool.submit(worker)
            assert ready.wait(5)
            deadline = monotonic() + 3
            while True:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT cardinality(pg_blocking_pids(%s))", [worker_pid[0]]
                    )
                    blocked = cursor.fetchone()[0] > 0
                if blocked or future.done() or monotonic() >= deadline:
                    break
                sleep(0.01)
            assert blocked
            delete_time_slot(time_slot)
        future.result(timeout=6)
    assert not TimeSlot.objects.filter(pk=time_slot.pk).exists()
    assert not Booking.objects.exists()
