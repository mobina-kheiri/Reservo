from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from time import monotonic, sleep

import pytest
from django.db import connection, transaction
from django.utils import timezone

from bookings.exceptions import ServiceInactiveError, SlotStartedError
from bookings.models import Booking
from bookings.services import book_time_slot
from businesses.models import Service
from businesses.services import update_service

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("first", ["deactivate", "book", "time_passes"])
def test_booking_and_service_update_wait_for_same_service_row(
    customer, service, time_slot, monkeypatch, first
):
    ready = Event()
    worker_pid = []
    clock = [timezone.now()]
    monkeypatch.setattr("bookings.services.timezone.now", lambda: clock[0])

    def worker():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
                cursor.execute("SELECT pg_backend_pid()")
                worker_pid.append(cursor.fetchone()[0])
            ready.set()
            if first == "book":
                update_service(service, is_active=False)
            else:
                expected = (
                    ServiceInactiveError if first == "deactivate" else SlotStartedError
                )
                with pytest.raises(expected):
                    book_time_slot(customer, time_slot)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            if first == "book":
                booking = book_time_slot(customer, time_slot)
            else:
                Service.objects.select_for_update().get(pk=service.pk)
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
            if first == "deactivate":
                update_service(service, is_active=False)
            elif first == "time_passes":
                clock[0] = time_slot.start_time + timedelta(seconds=1)
        future.result(timeout=6)
    service.refresh_from_db()
    time_slot.refresh_from_db()
    if first == "book":
        booking.refresh_from_db()
        assert booking.status == "confirmed"
        assert Booking.objects.count() == 1
        assert time_slot.status == "booked"
        assert service.is_active is False
    else:
        assert not Booking.objects.exists()
        assert time_slot.status == "available"
        assert service.is_active is (first == "time_passes")


def test_stale_service_edit_does_not_reactivate(service):
    update_service(service, is_active=False)
    updated = update_service(service, name="New name")
    assert updated.name == "New name"
    assert updated.is_active is False
    service.refresh_from_db()
    assert service.is_active is False


def test_service_patch_serializes_fresh_result(api_client, owner, service, monkeypatch):
    from businesses.serializers import ServiceSerializer

    original_update = ServiceSerializer.update

    def update_after_deactivation(self, instance, validated_data):
        update_service(service, is_active=False)
        return original_update(self, instance, validated_data)

    monkeypatch.setattr(ServiceSerializer, "update", update_after_deactivation)
    api_client.force_authenticate(owner)
    response = api_client.patch(
        f"/api/v1/services/{service.pk}/", {"name": "New name"}, format="json"
    )
    assert response.status_code == 200
    assert response.data["name"] == "New name"
    assert response.data["is_active"] is False
    service.refresh_from_db()
    assert service.is_active is False


def test_service_update_rolls_back_unexpected_failure(service, monkeypatch):
    original_save = Service.save

    def broken_save(self, *args, **kwargs):
        original_save(self, *args, **kwargs)
        raise RuntimeError("write failed")

    monkeypatch.setattr(Service, "save", broken_save)
    with pytest.raises(RuntimeError, match="write failed"):
        update_service(service, is_active=False)
    service.refresh_from_db()
    assert service.is_active is True
