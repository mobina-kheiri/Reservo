from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep

import pytest
from django.db import connection, transaction
from rest_framework.exceptions import ValidationError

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
    with pytest.raises(ValidationError):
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
            with pytest.raises(ValidationError):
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
