from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from bookings.services import book_time_slot, cancel_booking
from businesses.models import BusinessProfile, Category, Service, TimeSlot

pytestmark = pytest.mark.django_db

BUSINESSES_URL = "/api/v1/businesses/"
SERVICES_URL = "/api/v1/services/"
TIME_SLOTS_URL = "/api/v1/time-slots/"


def business_url(business):
    return f"{BUSINESSES_URL}{business.id}/"


def time_slot_url(time_slot):
    return f"{TIME_SLOTS_URL}{time_slot.id}/"


def in_days(days):
    return (timezone.now() + timedelta(days=days)).isoformat()


def test_anyone_can_list_and_read_businesses(api_client, business):
    list_response = api_client.get(BUSINESSES_URL)
    detail_response = api_client.get(business_url(business))

    assert list_response.status_code == 200
    assert detail_response.status_code == 200


@pytest.mark.parametrize("who, expected", [("anonymous", 401), ("customer", 403)])
def test_only_business_owners_can_create_a_business(
    api_client, request, category, who, expected
):
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.post(
        BUSINESSES_URL, {"name": "New Salon", "city": "Shiraz", "category": "salon"}
    )

    assert response.status_code == expected
    assert not BusinessProfile.objects.filter(name="New Salon").exists()


def test_owner_can_create_a_business(api_client, owner, category):
    api_client.force_authenticate(owner)

    response = api_client.post(
        BUSINESSES_URL, {"name": "New Salon", "city": "Shiraz", "category": "salon"}
    )

    assert response.status_code == 201
    assert BusinessProfile.objects.get(name="New Salon").owner == owner


@pytest.mark.parametrize(
    "who, expected",
    [("anonymous", 401), ("customer", 403), ("other_owner", 403)],
)
def test_only_the_owner_can_edit_a_business(
    api_client, request, business, who, expected
):
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.patch(business_url(business), {"city": "Hacked"})

    assert response.status_code == expected
    business.refresh_from_db()
    assert business.city == "Tehran"


@pytest.mark.parametrize(
    "who, expected",
    [("anonymous", 401), ("customer", 403), ("other_owner", 403)],
)
def test_only_the_owner_can_delete_a_business(
    api_client, request, business, who, expected
):
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.delete(business_url(business))

    assert response.status_code == expected
    assert BusinessProfile.objects.filter(pk=business.pk).exists()


def test_owner_can_edit_own_business(api_client, owner, business):
    api_client.force_authenticate(owner)

    response = api_client.patch(business_url(business), {"city": "Shiraz"})

    assert response.status_code == 200
    business.refresh_from_db()
    assert business.city == "Shiraz"


def test_owner_can_delete_own_business(api_client, owner, business):
    api_client.force_authenticate(owner)

    response = api_client.delete(business_url(business))

    assert response.status_code == 204
    assert not BusinessProfile.objects.filter(pk=business.pk).exists()


@pytest.mark.parametrize(
    ("who", "expected_status"),
    [
        ("anonymous", 401),
        ("customer", 403),
        ("other_owner", 403),
    ],
)
def test_only_the_owner_can_edit_a_service(
    api_client,
    request,
    who,
    expected_status,
    service,
):
    user = request.getfixturevalue(who)
    api_client.force_authenticate(user=user)

    response = api_client.patch(
        f"{SERVICES_URL}{service.id}/",
        {"price": "30.00"},
        format="json",
    )

    assert response.status_code == expected_status

    service.refresh_from_db()
    assert service.price == Decimal("20.00")


def test_other_owner_cannot_create_service_for_another_business(
    api_client,
    other_owner,
    business,
):
    api_client.force_authenticate(user=other_owner)

    initial_count = Service.objects.count()

    response = api_client.post(
        SERVICES_URL,
        {
            "business": business.id,
            "name": "New Service",
            "duration": "00:30:00",
            "price": "100.00",
        },
        format="json",
    )

    assert response.status_code == 400
    assert "business" in response.data["error"]["details"]
    assert Service.objects.count() == initial_count


@pytest.mark.parametrize(
    ("who", "expected_status"), [("anonymous", 401), ("customer", 403)]
)
def test_only_business_owners_can_create_a_time_slot(
    api_client, request, service, who, expected_status
):
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.post(
        TIME_SLOTS_URL,
        {"service": service.id, "start_time": in_days(5)},
        format="json",
    )

    assert response.status_code == expected_status
    assert not TimeSlot.objects.exists()


def test_other_owner_cannot_create_a_time_slot_for_another_service(
    api_client, other_owner, service
):
    api_client.force_authenticate(other_owner)

    response = api_client.post(
        TIME_SLOTS_URL,
        {"service": service.id, "start_time": in_days(5)},
        format="json",
    )

    assert response.status_code == 400
    assert "service" in response.data["error"]["details"]
    assert not TimeSlot.objects.exists()


def test_time_slot_cannot_start_in_the_past(api_client, owner, service):
    api_client.force_authenticate(owner)

    response = api_client.post(
        TIME_SLOTS_URL,
        {"service": service.id, "start_time": in_days(-1)},
        format="json",
    )

    assert response.status_code == 400
    assert "start_time" in response.data["error"]["details"]
    assert not TimeSlot.objects.exists()


@pytest.mark.parametrize(
    ("who", "expected_status"),
    [("anonymous", 401), ("customer", 403), ("other_owner", 403)],
)
def test_only_the_owner_can_edit_a_time_slot(
    api_client, request, time_slot, who, expected_status
):
    original_start = time_slot.start_time
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.patch(
        time_slot_url(time_slot), {"start_time": in_days(6)}, format="json"
    )

    assert response.status_code == expected_status
    time_slot.refresh_from_db()
    assert time_slot.start_time == original_start


@pytest.mark.parametrize(
    ("who", "expected_status"),
    [("anonymous", 401), ("customer", 403), ("other_owner", 403)],
)
def test_only_the_owner_can_delete_a_time_slot(
    api_client, request, time_slot, who, expected_status
):
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.delete(time_slot_url(time_slot))

    assert response.status_code == expected_status
    assert TimeSlot.objects.filter(pk=time_slot.pk).exists()


def test_owner_can_delete_a_free_time_slot(api_client, owner, time_slot):
    api_client.force_authenticate(owner)

    response = api_client.delete(time_slot_url(time_slot))

    assert response.status_code == 204
    assert not TimeSlot.objects.filter(pk=time_slot.pk).exists()


def test_time_slot_cannot_move_to_another_service(
    api_client, owner, business, time_slot
):
    nails = Service.objects.create(
        business=business,
        name="Nails",
        duration=timedelta(minutes=45),
        price=Decimal("15.00"),
    )
    api_client.force_authenticate(owner)

    response = api_client.patch(
        time_slot_url(time_slot), {"service": nails.id}, format="json"
    )

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "slot_service_change",
            "message": "The service of a time slot cannot be changed.",
        }
    }
    time_slot.refresh_from_db()
    assert time_slot.service_id != nails.id


def test_time_slot_can_be_saved_with_the_same_service(
    api_client, owner, service, time_slot
):
    api_client.force_authenticate(owner)

    response = api_client.patch(
        time_slot_url(time_slot), {"service": service.id}, format="json"
    )

    assert response.status_code == 200


def test_owner_cannot_delete_a_booked_time_slot(
    api_client,
    owner,
    booked_time_slot,
):
    api_client.force_authenticate(user=owner)

    response = api_client.delete(time_slot_url(booked_time_slot))

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "booked_slot_deletion",
            "message": "A booked time slot cannot be deleted.",
        }
    }
    assert TimeSlot.objects.filter(pk=booked_time_slot.pk).exists()


def test_owner_cannot_edit_a_booked_time_slot(api_client, owner, booked_time_slot):
    original_start = booked_time_slot.start_time
    api_client.force_authenticate(owner)

    response = api_client.patch(
        time_slot_url(booked_time_slot), {"start_time": in_days(6)}, format="json"
    )

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "booked_slot_update",
            "message": "A booked time slot cannot be changed.",
        }
    }
    booked_time_slot.refresh_from_db()
    assert booked_time_slot.start_time == original_start


def test_owner_cannot_delete_a_time_slot_with_booking_history(
    api_client, owner, customer, time_slot
):

    booking = book_time_slot(customer, time_slot)
    cancel_booking(booking, customer)

    api_client.force_authenticate(user=owner)
    response = api_client.delete(time_slot_url(time_slot))

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "slot_history_deletion",
            "message": "This time slot has booking history and cannot be deleted.",
        }
    }
    assert TimeSlot.objects.filter(pk=time_slot.pk).exists()


@pytest.mark.parametrize(
    ("action", "start_status", "expected_status"),
    [
        ("close", TimeSlot.Status.AVAILABLE, 403),
        # D4: another owner cannot even see my closed slot -> 404, not 403
        ("reopen", TimeSlot.Status.CLOSED, 404),
    ],
)
def test_other_owner_cannot_close_or_reopen_my_time_slot(
    api_client, other_owner, time_slot, action, start_status, expected_status
):
    TimeSlot.objects.filter(pk=time_slot.pk).update(status=start_status)
    api_client.force_authenticate(other_owner)

    response = api_client.post(f"{time_slot_url(time_slot)}{action}/")

    assert response.status_code == expected_status
    time_slot.refresh_from_db()
    assert time_slot.status == start_status


def test_owner_can_close_and_reopen_own_time_slot(api_client, owner, time_slot):
    api_client.force_authenticate(owner)

    close_response = api_client.post(f"{time_slot_url(time_slot)}close/")
    reopen_response = api_client.post(f"{time_slot_url(time_slot)}reopen/")

    assert close_response.status_code == 200
    assert close_response.data["status"] == "closed"
    assert reopen_response.status_code == 200
    assert reopen_response.data["status"] == "available"


def test_a_booked_time_slot_cannot_be_closed(api_client, owner, booked_time_slot):
    api_client.force_authenticate(owner)

    response = api_client.post(f"{time_slot_url(booked_time_slot)}close/")

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "slot_close_not_allowed",
            "message": "Only available time slots can be closed.",
        }
    }
    booked_time_slot.refresh_from_db()
    assert booked_time_slot.status == TimeSlot.Status.BOOKED


def test_only_a_closed_time_slot_can_be_reopened(api_client, owner, time_slot):
    api_client.force_authenticate(owner)

    response = api_client.post(f"{time_slot_url(time_slot)}reopen/")

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "slot_reopen_not_allowed",
            "message": "Only closed time slots can be reopened.",
        }
    }
    time_slot.refresh_from_db()
    assert time_slot.status == TimeSlot.Status.AVAILABLE


@pytest.mark.parametrize(
    ("who", "expected_status"), [("customer", 403), ("anonymous", 401)]
)
def test_only_business_owners_can_close_a_time_slot(
    api_client, request, time_slot, who, expected_status
):
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.post(f"{time_slot_url(time_slot)}close/")

    assert response.status_code == expected_status
    time_slot.refresh_from_db()
    assert time_slot.status == TimeSlot.Status.AVAILABLE


def test_close_must_be_a_post(api_client, owner, time_slot):
    api_client.force_authenticate(owner)

    response = api_client.get(f"{time_slot_url(time_slot)}close/")

    assert response.status_code == 405
    time_slot.refresh_from_db()
    assert time_slot.status == TimeSlot.Status.AVAILABLE


def test_anonymous_can_list_time_slots(api_client, time_slot):
    response = api_client.get(TIME_SLOTS_URL)

    assert response.status_code == 200
    assert [item["id"] for item in response.data["results"]] == [time_slot.id]


# --- D4: who sees closed time slots ---


@pytest.mark.parametrize("who", ["anonymous", "customer", "other_owner"])
def test_closed_time_slot_is_hidden_from_others(
    api_client, request, closed_time_slot, who
):
    api_client.force_authenticate(request.getfixturevalue(who))

    list_response = api_client.get(TIME_SLOTS_URL)
    detail_response = api_client.get(time_slot_url(closed_time_slot))

    assert list_response.status_code == 200
    assert list_response.data["results"] == []
    assert detail_response.status_code == 404


def test_owner_sees_own_closed_time_slot(api_client, owner, closed_time_slot):
    api_client.force_authenticate(owner)

    list_response = api_client.get(TIME_SLOTS_URL)
    detail_response = api_client.get(time_slot_url(closed_time_slot))

    assert [item["id"] for item in list_response.data["results"]] == [
        closed_time_slot.id
    ]
    assert detail_response.status_code == 200
    assert detail_response.data["status"] == "closed"


def test_booked_time_slots_stay_visible_to_everyone(api_client, booked_time_slot):
    # D4 hides only closed slots; booked ones show "this time is taken"
    response = api_client.get(TIME_SLOTS_URL)

    assert [item["status"] for item in response.data["results"]] == ["booked"]


# --- Query filters: ?business= and ?service= ---


def test_services_can_be_filtered_by_business(api_client, service, other_owner):
    other_business = BusinessProfile.objects.create(
        owner=other_owner, category=service.business.category, name="Salon Two"
    )
    Service.objects.create(
        business=other_business,
        name="Shave",
        duration=timedelta(minutes=15),
        price=Decimal("10.00"),
    )

    response = api_client.get(SERVICES_URL, {"business": service.business_id})

    assert response.status_code == 200
    assert [item["id"] for item in response.data["results"]] == [service.id]


def test_time_slots_can_be_filtered_by_service(api_client, time_slot):
    other_service = Service.objects.create(
        business=time_slot.service.business,
        name="Colour",
        duration=timedelta(minutes=60),
        price=Decimal("50.00"),
    )
    TimeSlot.objects.create(
        service=other_service,
        start_time=time_slot.start_time,
        end_time=time_slot.start_time + other_service.duration,
    )

    response = api_client.get(TIME_SLOTS_URL, {"service": time_slot.service_id})

    assert response.status_code == 200
    assert [item["id"] for item in response.data["results"]] == [time_slot.id]


@pytest.mark.parametrize(
    "url, param",
    [(SERVICES_URL, "business"), (TIME_SLOTS_URL, "service")],
)
# "3.5" would silently become id 3 and "1e3" id 1000: refuse them too
@pytest.mark.parametrize("value", ["abc", "3.5", "1e3"])
def test_a_filter_value_that_is_not_a_whole_number_is_a_400(
    api_client, db, url, param, value
):
    # A bad value is the client's mistake: 400 naming the parameter, not a 500
    response = api_client.get(url, {param: value})

    assert response.status_code == 400
    assert param in response.data["error"]["details"]


# --- Inactive services: hidden like closed slots (D4) ---


def service_url(service):
    return f"{SERVICES_URL}{service.id}/"


@pytest.mark.parametrize("who", ["anonymous", "customer", "other_owner"])
def test_inactive_service_is_hidden_from_others(
    api_client, request, inactive_service, who
):
    api_client.force_authenticate(request.getfixturevalue(who))

    list_response = api_client.get(SERVICES_URL)
    detail_response = api_client.get(service_url(inactive_service))

    assert list_response.status_code == 200
    assert list_response.data["results"] == []
    assert detail_response.status_code == 404


def test_owner_sees_own_inactive_service(api_client, owner, inactive_service):
    api_client.force_authenticate(owner)

    list_response = api_client.get(SERVICES_URL)
    detail_response = api_client.get(service_url(inactive_service))

    assert [item["id"] for item in list_response.data["results"]] == [
        inactive_service.id
    ]
    assert detail_response.status_code == 200
    assert detail_response.data["is_active"] is False


def test_owner_can_switch_own_service_back_on(api_client, owner, inactive_service):
    api_client.force_authenticate(owner)

    response = api_client.patch(
        service_url(inactive_service), {"is_active": True}, format="json"
    )

    assert response.status_code == 200
    inactive_service.refresh_from_db()
    assert inactive_service.is_active is True


def test_active_services_stay_visible_to_everyone(api_client, service):
    response = api_client.get(SERVICES_URL)

    assert [item["id"] for item in response.data["results"]] == [service.id]


@pytest.mark.parametrize("who", ["anonymous", "customer", "other_owner"])
def test_time_slots_of_an_inactive_service_are_hidden_from_others(
    api_client, request, inactive_service, time_slot, who
):
    api_client.force_authenticate(request.getfixturevalue(who))

    list_response = api_client.get(TIME_SLOTS_URL)
    detail_response = api_client.get(time_slot_url(time_slot))

    assert list_response.status_code == 200
    assert list_response.data["results"] == []
    assert detail_response.status_code == 404


def test_owner_sees_time_slots_of_own_inactive_service(
    api_client, owner, inactive_service, time_slot
):
    api_client.force_authenticate(owner)

    list_response = api_client.get(TIME_SLOTS_URL)
    detail_response = api_client.get(time_slot_url(time_slot))

    assert [item["id"] for item in list_response.data["results"]] == [time_slot.id]
    assert detail_response.status_code == 200


# --- Business search and filters: ?search= ?category= ?city= ---


@pytest.fixture
def gym(db):
    return Category.objects.create(name="Gym", slug="gym")


def add_business(owner, category, name, city="Tehran", description=""):
    return BusinessProfile.objects.create(
        owner=owner, category=category, name=name, city=city, description=description
    )


def listed_names(response):
    assert response.status_code == 200
    return [item["name"] for item in response.data["results"]]


def test_search_finds_a_word_in_the_name(api_client, owner, category):
    add_business(owner, category, "Best Hair Salon")
    add_business(owner, category, "Nail Studio")

    response = api_client.get(BUSINESSES_URL, {"search": "HAIR"})

    assert listed_names(response) == ["Best Hair Salon"]


def test_search_finds_a_word_in_the_description(api_client, owner, category):
    add_business(owner, category, "Nail Studio", description="We also cut hair")
    add_business(owner, category, "Iron Gym")

    response = api_client.get(BUSINESSES_URL, {"search": "hair"})

    assert listed_names(response) == ["Nail Studio"]


def test_every_search_word_must_match(api_client, owner, category):
    add_business(owner, category, "Best Hair Salon")
    add_business(owner, category, "Hair Corner")

    response = api_client.get(BUSINESSES_URL, {"search": "best hair"})

    assert listed_names(response) == ["Best Hair Salon"]


def test_search_looks_only_at_name_and_description(api_client, owner, category):
    # City has its own filter (?city=); search must not mix it in
    add_business(owner, category, "Best Hair Salon", city="Tehran")

    response = api_client.get(BUSINESSES_URL, {"search": "tehran"})

    assert listed_names(response) == []


def test_businesses_can_be_filtered_by_category_slug(api_client, owner, category, gym):
    add_business(owner, category, "Best Hair Salon")
    add_business(owner, gym, "Iron Gym")

    response = api_client.get(BUSINESSES_URL, {"category": "gym"})

    assert listed_names(response) == ["Iron Gym"]


def test_an_unknown_category_gives_an_empty_list(api_client, business):
    response = api_client.get(BUSINESSES_URL, {"category": "no-such-category"})

    assert listed_names(response) == []


def test_city_ignores_upper_and_lower_case(api_client, owner, category):
    add_business(owner, category, "Best Hair Salon", city="Tehran")
    add_business(owner, category, "Shiraz Salon", city="Shiraz")

    response = api_client.get(BUSINESSES_URL, {"city": "TEHRAN"})

    assert listed_names(response) == ["Best Hair Salon"]


def test_city_must_be_the_whole_name(api_client, owner, category):
    add_business(owner, category, "Best Hair Salon", city="Tehran")

    response = api_client.get(BUSINESSES_URL, {"city": "teh"})

    assert listed_names(response) == []


def test_search_and_filters_work_together(api_client, owner, category, gym):
    add_business(owner, category, "Hair One", city="Tehran")
    add_business(owner, category, "Hair Two", city="Shiraz")
    add_business(owner, gym, "Hair Gym", city="Tehran")
    add_business(owner, category, "Nail One", city="Tehran")

    response = api_client.get(
        BUSINESSES_URL, {"search": "hair", "category": "salon", "city": "tehran"}
    )

    assert listed_names(response) == ["Hair One"]
