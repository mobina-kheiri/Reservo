from datetime import timedelta

import pytest
from django.urls import reverse

from bookings.services import book_time_slot, cancel_booking
from businesses.exceptions import BusinessDeletionError, ServiceDeletionError
from businesses.models import BusinessProfile, Service, TimeSlot
from businesses.services import delete_business, delete_service

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff_client(client, owner):
    owner.is_staff = True
    owner.is_superuser = True
    owner.save(update_fields=["is_staff", "is_superuser"])
    client.force_login(owner)
    return client


def delete_parent(kind, surface, target, api_client, owner, staff_client):
    if surface == "service":
        return (delete_service if kind == "service" else delete_business)(target)
    if surface == "api":
        api_client.force_authenticate(owner)
        return api_client.delete(
            f"/api/v1/{'services' if kind == 'service' else 'businesses'}/{target.pk}/"
        )
    model = "service" if kind == "service" else "businessprofile"
    if surface == "single":
        return staff_client.post(
            reverse(f"admin:businesses_{model}_delete", args=[target.pk]),
            {"post": "yes"},
            follow=True,
        )
    return staff_client.post(
        reverse(f"admin:businesses_{model}_changelist"),
        {"action": "delete_selected", "_selected_action": [target.pk], "post": "yes"},
        follow=True,
    )


@pytest.mark.parametrize("kind", ["service", "business"])
@pytest.mark.parametrize("surface", ["service", "api", "single", "bulk"])
def test_parent_deletion_allows_empty_child_slots(
    kind, surface, service, business, time_slot, api_client, owner, staff_client
):
    target = service if kind == "service" else business
    target_id = target.pk
    response = delete_parent(kind, surface, target, api_client, owner, staff_client)
    if surface == "api":
        assert response.status_code == 204
    elif surface != "service":
        assert response.status_code == 200
    assert (
        not (Service if kind == "service" else BusinessProfile)
        .objects.filter(pk=target_id)
        .exists()
    )
    assert not TimeSlot.objects.filter(pk=time_slot.pk).exists()
    if kind == "business":
        assert not Service.objects.filter(pk=service.pk).exists()
    else:
        assert BusinessProfile.objects.filter(pk=business.pk).exists()


@pytest.mark.parametrize("kind", ["service", "business"])
@pytest.mark.parametrize("surface", ["service", "api", "single", "bulk"])
@pytest.mark.parametrize(
    "history", ["booked_marker", "confirmed", "cancelled", "completed"]
)
def test_parent_deletion_refuses_and_preserves_tree(
    kind,
    surface,
    history,
    customer,
    service,
    business,
    time_slot,
    api_client,
    owner,
    staff_client,
):
    if history == "booked_marker":
        TimeSlot.objects.filter(pk=time_slot.pk).update(status="booked")
    else:
        booking = book_time_slot(customer, time_slot)
        if history == "cancelled":
            cancel_booking(booking, customer)
        elif history == "completed":
            from bookings.models import Booking

            Booking.objects.filter(pk=booking.pk).update(status="completed")
    target = service if kind == "service" else business
    expected = ServiceDeletionError if kind == "service" else BusinessDeletionError
    if surface == "service":
        with pytest.raises(expected):
            delete_parent(kind, surface, target, api_client, owner, staff_client)
    else:
        response = delete_parent(kind, surface, target, api_client, owner, staff_client)
        assert response.status_code == (400 if surface == "api" else 200)
        if surface == "api":
            assert response.json() == {
                "error": {"code": expected.code, "message": expected.message}
            }
        elif history == "booked_marker":
            assert expected.message in response.content.decode()
    assert BusinessProfile.objects.filter(pk=business.pk).exists()
    assert Service.objects.filter(pk=service.pk).exists()
    assert TimeSlot.objects.filter(pk=time_slot.pk).exists()
    if history != "booked_marker":
        booking.refresh_from_db()
        assert booking.status == history


@pytest.mark.parametrize("kind", ["service", "business"])
def test_parent_refusal_rolls_back_earlier_child_deletions(
    kind, service, business, time_slot
):
    second = TimeSlot.objects.create(
        service=service,
        start_time=time_slot.end_time,
        end_time=time_slot.end_time + timedelta(minutes=30),
        status="booked",
    )
    with pytest.raises(
        ServiceDeletionError if kind == "service" else BusinessDeletionError
    ):
        (delete_service if kind == "service" else delete_business)(
            service if kind == "service" else business
        )
    assert TimeSlot.objects.filter(pk__in=[time_slot.pk, second.pk]).count() == 2


@pytest.mark.parametrize("kind", ["service", "business"])
def test_parent_bulk_failure_restores_all_targets_and_logs(
    kind, service, business, time_slot, staff_client
):
    from django.contrib.admin.models import DELETION, LogEntry

    if kind == "service":
        second = Service.objects.create(
            business=business, name="Second", duration=timedelta(minutes=30), price=10
        )
        model = "service"
    else:
        second = BusinessProfile.objects.create(
            owner=business.owner, category=business.category, name="Second"
        )
        model = "businessprofile"
    blocked_service = (
        second
        if kind == "service"
        else Service.objects.create(
            business=second, name="Blocked", duration=timedelta(minutes=30), price=10
        )
    )
    TimeSlot.objects.create(
        service=blocked_service,
        start_time=time_slot.start_time,
        end_time=time_slot.end_time,
        status="booked",
    )
    target = service if kind == "service" else business
    before = LogEntry.objects.filter(action_flag=DELETION).count()
    response = staff_client.post(
        reverse(f"admin:businesses_{model}_changelist"),
        {
            "action": "delete_selected",
            "_selected_action": [target.pk, second.pk],
            "post": "yes",
        },
        follow=True,
    )
    assert response.status_code == 200
    assert type(target).objects.filter(pk__in=[target.pk, second.pk]).count() == 2
    assert TimeSlot.objects.filter(pk=time_slot.pk).exists()
    assert LogEntry.objects.filter(action_flag=DELETION).count() == before
