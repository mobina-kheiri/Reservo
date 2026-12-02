import pytest
from django.urls import reverse

from businesses.admin import ServiceAdmin
from businesses.models import Service
from businesses.services import update_service

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff_client(client, owner):
    owner.is_staff = True
    owner.is_superuser = True
    owner.save(update_fields=["is_staff", "is_superuser"])
    client.force_login(owner)
    return client


def service_data(service, **changes):
    data = {
        "business": service.business_id,
        "name": service.name,
        "description": service.description,
        "duration": "00:30:00",
        "price": str(service.price),
        "is_active": "on",
        "_save": "Save",
    }
    data.update(changes)
    return data


def test_service_admin_edit_calls_service_with_changed_fields(
    staff_client, service, monkeypatch
):
    calls = []

    def record_update(instance, **changes):
        calls.append(changes)
        return update_service(instance, **changes)

    monkeypatch.setattr("businesses.admin.update_service", record_update)
    response = staff_client.post(
        reverse("admin:businesses_service_change", args=[service.pk]),
        service_data(service, name="New name"),
    )
    assert response.status_code == 302
    assert calls == [{"name": "New name"}]
    service.refresh_from_db()
    assert service.name == "New name"


def test_service_admin_deactivation_calls_service(staff_client, service):
    data = service_data(service)
    del data["is_active"]
    response = staff_client.post(
        reverse("admin:businesses_service_change", args=[service.pk]), data
    )
    assert response.status_code == 302
    service.refresh_from_db()
    assert service.is_active is False


def test_service_admin_rename_preserves_deactivation_after_form_validation(
    staff_client, service, monkeypatch
):
    original_save_model = ServiceAdmin.save_model

    def save_after_deactivation(self, request, obj, form, change):
        update_service(service, is_active=False)
        original_save_model(self, request, obj, form, change)
        assert obj.is_active is False

    monkeypatch.setattr(ServiceAdmin, "save_model", save_after_deactivation)
    response = staff_client.post(
        reverse("admin:businesses_service_change", args=[service.pk]),
        service_data(service, name="New name"),
    )
    assert response.status_code == 302
    service.refresh_from_db()
    assert service.name == "New name"
    assert service.is_active is False


def test_service_admin_can_still_create_service(staff_client, business):
    response = staff_client.post(
        reverse("admin:businesses_service_add"),
        {
            "business": business.pk,
            "name": "New service",
            "duration": "00:20:00",
            "price": "15.00",
            "is_active": "on",
            "_save": "Save",
        },
    )
    assert response.status_code == 302
    assert Service.objects.filter(
        business=business, name="New service", is_active=True
    ).exists()


def slot_data(service, start):
    from django.utils import timezone

    local = timezone.localtime(start)
    return {
        "service": service.pk,
        "start_time_0": local.strftime("%Y-%m-%d"),
        "start_time_1": local.strftime("%H:%M:%S"),
        "_save": "Save",
    }


def test_slot_admin_creation_computes_end_and_ignores_forged_state(
    staff_client, service
):
    from datetime import timedelta

    from django.utils import timezone

    from businesses.models import TimeSlot

    start = (timezone.now() + timedelta(days=3)).replace(microsecond=0)
    data = slot_data(service, start)
    data.update(status="booked", end_time_0="2099-01-01", end_time_1="00:00:00")
    response = staff_client.post(reverse("admin:businesses_timeslot_add"), data)
    assert response.status_code == 302
    slot = TimeSlot.objects.get(service=service)
    assert slot.start_time == start
    assert slot.end_time == start + service.duration
    assert slot.status == "available"


@pytest.mark.parametrize(
    "kind,message",
    [
        ("past", "Start time must be in the future."),
        ("overlap", "This time overlaps another time slot of the same service."),
    ],
)
def test_slot_admin_creation_reports_service_errors(
    staff_client, time_slot, kind, message
):
    from datetime import timedelta

    from django.utils import timezone

    from businesses.models import TimeSlot

    start = (
        timezone.now() - timedelta(days=1) if kind == "past" else time_slot.start_time
    )
    response = staff_client.post(
        reverse("admin:businesses_timeslot_add"),
        slot_data(time_slot.service, start),
        follow=True,
    )
    assert response.status_code == 200
    assert message in response.content.decode()
    assert TimeSlot.objects.count() == 1
    assert "was added successfully" not in response.content.decode()


def test_slot_admin_edit_uses_service_and_preserves_state(staff_client, time_slot):
    from datetime import timedelta

    start = time_slot.start_time + timedelta(hours=2)
    data = slot_data(time_slot.service, start)
    data["status"] = "booked"
    response = staff_client.post(
        reverse("admin:businesses_timeslot_change", args=[time_slot.pk]), data
    )
    assert response.status_code == 302
    time_slot.refresh_from_db()
    assert time_slot.start_time == start
    assert time_slot.end_time == start + time_slot.service.duration
    assert time_slot.status == "available"


def test_slot_admin_edit_refuses_booking_after_validation(
    staff_client, customer, time_slot, monkeypatch
):
    from datetime import timedelta

    from bookings.services import book_time_slot
    from businesses.admin import TimeSlotAdmin

    original = TimeSlotAdmin.save_model
    old_start = time_slot.start_time

    def book_before_save(self, request, obj, form, change):
        book_time_slot(customer, time_slot)
        original(self, request, obj, form, change)

    monkeypatch.setattr(TimeSlotAdmin, "save_model", book_before_save)
    response = staff_client.post(
        reverse("admin:businesses_timeslot_change", args=[time_slot.pk]),
        slot_data(time_slot.service, old_start + timedelta(hours=2)),
        follow=True,
    )
    assert response.status_code == 200
    assert "A booked time slot cannot be changed." in response.content.decode()
    time_slot.refresh_from_db()
    assert time_slot.start_time == old_start
    # The simulated competing write shares this request transaction and rolls back too.


@pytest.mark.parametrize("mode", ["single", "bulk"])
def test_slot_admin_deletes_through_service(staff_client, time_slot, monkeypatch, mode):
    from businesses.models import TimeSlot
    from businesses.services import delete_time_slot

    called = []

    def record_delete(slot):
        called.append(slot.pk)
        delete_time_slot(slot)

    monkeypatch.setattr("businesses.admin.delete_time_slot", record_delete)
    if mode == "single":
        url = reverse("admin:businesses_timeslot_delete", args=[time_slot.pk])
        data = {"post": "yes"}
    else:
        url = reverse("admin:businesses_timeslot_changelist")
        data = {
            "action": "delete_selected",
            "_selected_action": [time_slot.pk],
            "post": "yes",
        }
    response = staff_client.post(url, data)
    assert response.status_code == 302
    assert called == [time_slot.pk]
    assert not TimeSlot.objects.filter(pk=time_slot.pk).exists()


@pytest.mark.parametrize("mode", ["single", "bulk"])
def test_slot_admin_refuses_booked_marker_deletion(
    staff_client, booked_time_slot, mode
):
    from businesses.models import TimeSlot

    if mode == "single":
        url = reverse("admin:businesses_timeslot_delete", args=[booked_time_slot.pk])
        data = {"post": "yes"}
    else:
        url = reverse("admin:businesses_timeslot_changelist")
        data = {
            "action": "delete_selected",
            "_selected_action": [booked_time_slot.pk],
            "post": "yes",
        }
    response = staff_client.post(url, data, follow=True)
    assert response.status_code == 200
    assert "A booked time slot cannot be deleted." in response.content.decode()
    assert TimeSlot.objects.filter(pk=booked_time_slot.pk).exists()
    assert "Successfully deleted" not in response.content.decode()


def test_slot_admin_bulk_failure_rolls_back_deletions_and_logs(staff_client, time_slot):
    from datetime import timedelta

    from django.contrib.admin.models import DELETION, LogEntry

    from businesses.models import TimeSlot

    second = TimeSlot.objects.create(
        service=time_slot.service,
        start_time=time_slot.end_time,
        end_time=time_slot.end_time + timedelta(minutes=30),
        status="booked",
    )
    logs_before = LogEntry.objects.filter(action_flag=DELETION).count()
    response = staff_client.post(
        reverse("admin:businesses_timeslot_changelist"),
        {
            "action": "delete_selected",
            "_selected_action": [time_slot.pk, second.pk],
            "post": "yes",
        },
        follow=True,
    )
    assert response.status_code == 200
    assert "A booked time slot cannot be deleted." in response.content.decode()
    assert TimeSlot.objects.filter(pk__in=[time_slot.pk, second.pk]).count() == 2
    assert LogEntry.objects.filter(action_flag=DELETION).count() == logs_before


@pytest.mark.parametrize("mode", ["single", "bulk"])
def test_slot_admin_keeps_cancelled_booking_history(
    staff_client, customer, time_slot, mode
):
    from bookings.services import book_time_slot, cancel_booking
    from businesses.models import TimeSlot

    booking = book_time_slot(customer, time_slot)
    cancel_booking(booking, customer)
    if mode == "single":
        url = reverse("admin:businesses_timeslot_delete", args=[time_slot.pk])
        data = {"post": "yes"}
    else:
        url = reverse("admin:businesses_timeslot_changelist")
        data = {
            "action": "delete_selected",
            "_selected_action": [time_slot.pk],
            "post": "yes",
        }
    response = staff_client.post(url, data, follow=True)
    assert response.status_code == 200
    assert TimeSlot.objects.filter(pk=time_slot.pk).exists()
    booking.refresh_from_db()
    assert booking.status == "cancelled"


@pytest.mark.parametrize(
    "kind,message",
    [
        ("overlap", "This time overlaps another time slot of the same service."),
        ("service", "The service of a time slot cannot be changed."),
    ],
)
def test_slot_admin_edit_reports_other_business_errors(
    staff_client, time_slot, kind, message
):
    from datetime import timedelta

    from businesses.models import TimeSlot

    second = TimeSlot.objects.create(
        service=time_slot.service,
        start_time=time_slot.end_time + timedelta(hours=1),
        end_time=time_slot.end_time + timedelta(hours=1, minutes=30),
    )
    original_times = (second.start_time, second.end_time)
    data = slot_data(second.service, second.start_time)
    if kind == "overlap":
        data = slot_data(second.service, time_slot.start_time)
    else:
        other = Service.objects.create(
            business=time_slot.service.business,
            name="Other",
            duration=timedelta(minutes=30),
            price=10,
        )
        data["service"] = other.pk
    response = staff_client.post(
        reverse("admin:businesses_timeslot_change", args=[second.pk]), data, follow=True
    )
    assert response.status_code == 200
    assert message in response.content.decode()
    second.refresh_from_db()
    assert second.service_id == time_slot.service_id
    assert (second.start_time, second.end_time) == original_times


def test_slot_admin_no_time_change_preserves_snapshot(staff_client, time_slot):
    from datetime import timedelta

    original_end = time_slot.end_time
    service = time_slot.service
    service.duration = timedelta(minutes=45)
    service.save(update_fields=["duration"])
    response = staff_client.post(
        reverse("admin:businesses_timeslot_change", args=[time_slot.pk]),
        slot_data(service, time_slot.start_time),
    )
    assert response.status_code == 302
    time_slot.refresh_from_db()
    assert time_slot.end_time == original_end


def test_slot_admin_does_not_hide_unexpected_errors(
    staff_client, time_slot, monkeypatch
):
    from datetime import timedelta

    def fail(*args, **kwargs):
        raise RuntimeError("unexpected failure")

    monkeypatch.setattr("businesses.admin.update_time_slot", fail)
    original_start = time_slot.start_time
    with pytest.raises(RuntimeError, match="unexpected failure"):
        staff_client.post(
            reverse("admin:businesses_timeslot_change", args=[time_slot.pk]),
            slot_data(time_slot.service, original_start + timedelta(hours=2)),
        )
    time_slot.refresh_from_db()
    assert time_slot.start_time == original_start
