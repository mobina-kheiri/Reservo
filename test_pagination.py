import pytest

from businesses.models import BusinessProfile

pytestmark = pytest.mark.django_db


def test_pages_preserve_filters_and_break_name_ties(api_client, owner, category):
    businesses = BusinessProfile.objects.bulk_create(
        [
            BusinessProfile(owner=owner, category=category, name="Salon", city="Tehran")
            for _ in range(45)
        ]
    )
    BusinessProfile.objects.create(
        owner=owner, category=category, name="Other", city="Shiraz"
    )
    response = api_client.get("/api/v1/businesses/", {"city": "tehran"})
    seen = []
    for size in [20, 20, 5]:
        assert response.status_code == 200
        assert response.data["count"] == 45
        assert len(response.data["results"]) == size
        seen.extend(item["id"] for item in response.data["results"])
        if response.data["next"]:
            assert "city=tehran" in response.data["next"]
            response = api_client.get(response.data["next"])
    assert response.data["next"] is None
    assert response.data["previous"] is not None
    assert seen == [business.id for business in businesses]


def test_empty_page_shape(api_client):
    response = api_client.get("/api/v1/businesses/")
    assert response.data == {"count": 0, "next": None, "previous": None, "results": []}


@pytest.mark.parametrize("page", ["abc", "0", "-1", "999"])
def test_invalid_pages_are_404(api_client, page):
    assert api_client.get("/api/v1/businesses/", {"page": page}).status_code == 404


def test_page_size_is_fixed(api_client, owner, category):
    BusinessProfile.objects.bulk_create(
        [
            BusinessProfile(
                owner=owner, category=category, name=f"Salon {i:02}", city="Tehran"
            )
            for i in range(21)
        ]
    )
    response = api_client.get("/api/v1/businesses/", {"page_size": 100})
    assert len(response.data["results"]) == 20
