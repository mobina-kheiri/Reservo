from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from bookings.services import book_time_slot, complete_booking, create_review
from businesses.models import BusinessProfile, Service, TimeSlot

pytestmark = pytest.mark.django_db

REVIEWS_URL = "/api/v1/reviews/"


def review_url(review):
    return f"{REVIEWS_URL}{review.id}/"


def add_review(customer, service, days_ago, rating=5):
    """Make a review the real way, for a new slot that ended `days_ago` days ago."""
    start = timezone.now() - timedelta(days=days_ago)
    slot = TimeSlot.objects.create(
        service=service, start_time=start, end_time=start + service.duration
    )
    booking = complete_booking(book_time_slot(customer, slot))
    return create_review(customer, booking, rating)


def test_anyone_can_list_reviews(api_client, review):
    response = api_client.get(REVIEWS_URL)

    assert response.status_code == 200
    assert [item["id"] for item in response.data] == [review.id]


def test_anyone_can_read_one_review(api_client, review):
    response = api_client.get(review_url(review))

    assert response.status_code == 200
    assert response.data["id"] == review.id
    assert response.data["rating"] == 4
    assert response.data["comment"] == "Good"


def test_a_review_shows_only_its_public_fields(api_client, review):
    # Exact keys on purpose: a new field must be a decision, not an accident.
    # No "booking" (ids stay private) and nothing else about the customer (R6)
    response = api_client.get(review_url(review))

    assert set(response.data) == {
        "id",
        "reviewer",
        "rating",
        "comment",
        "created_at",
        "updated_at",
    }


def test_the_reviewer_is_shown_by_first_name_only(api_client, review):
    response = api_client.get(review_url(review))

    assert response.data["reviewer"] == "Sara"


def test_a_reviewer_without_a_first_name_is_anonymous(api_client, customer, review):
    customer.first_name = ""
    customer.save(update_fields=["first_name"])

    response = api_client.get(review_url(review))

    assert response.data["reviewer"] == "Anonymous"


def test_reviews_are_listed_newest_first(api_client, customer, service):
    first = add_review(customer, service, days_ago=3)
    second = add_review(customer, service, days_ago=2)

    response = api_client.get(REVIEWS_URL)

    assert [item["id"] for item in response.data] == [second.id, first.id]


def test_listing_reviews_has_no_n_plus_one_queries(api_client, customer, service):
    add_review(customer, service, days_ago=1)
    with CaptureQueriesContext(connection) as one_review:
        api_client.get(REVIEWS_URL)

    for days_ago in range(2, 5):
        add_review(customer, service, days_ago=days_ago)
    with CaptureQueriesContext(connection) as four_reviews:
        response = api_client.get(REVIEWS_URL)

    assert len(response.data) == 4
    assert len(four_reviews) == len(one_review)


# --- ?business= filter ---


def test_reviews_can_be_filtered_by_business(
    api_client, customer, service, other_owner
):
    other_business = BusinessProfile.objects.create(
        owner=other_owner, category=service.business.category, name="Salon Two"
    )
    other_service = Service.objects.create(
        business=other_business,
        name="Shave",
        duration=timedelta(minutes=15),
        price=Decimal("10.00"),
    )
    # Two services on purpose: a filter on one service's id cannot return both
    second_service = Service.objects.create(
        business=service.business,
        name="Colour",
        duration=timedelta(minutes=60),
        price=Decimal("50.00"),
    )
    older = add_review(customer, service, days_ago=3)
    newer = add_review(customer, second_service, days_ago=2)
    add_review(customer, other_service, days_ago=1)

    response = api_client.get(REVIEWS_URL, {"business": service.business_id})

    assert response.status_code == 200
    assert [item["id"] for item in response.data] == [newer.id, older.id]


def test_filtering_by_an_unknown_business_gives_an_empty_list(api_client, review):
    response = api_client.get(REVIEWS_URL, {"business": 999999})

    assert response.status_code == 200
    assert response.data == []


@pytest.mark.parametrize("value", ["abc", "3.5", "1e3"])
def test_a_business_filter_that_is_not_a_whole_number_is_a_400(api_client, value):
    response = api_client.get(REVIEWS_URL, {"business": value})

    assert response.status_code == 400
    assert "business" in response.data
