from decimal import Decimal

import pytest

from businesses.models import BusinessProfile, Service

pytestmark = pytest.mark.django_db

BUSINESSES_URL = "/api/v1/businesses/"
SERVICES_URL = "/api/v1/services/"


def business_url(business):
    return f"{BUSINESSES_URL}{business.id}/"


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
    assert "business" in response.data
    assert Service.objects.count() == initial_count
