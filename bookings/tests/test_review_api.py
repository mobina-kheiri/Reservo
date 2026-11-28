from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from bookings.models import Review
from bookings.services import book_time_slot, complete_booking, create_review
from businesses.models import BusinessProfile, Service, TimeSlot

pytestmark = pytest.mark.django_db

REVIEWS_URL = "/api/v1/reviews/"


def review_url(review):
    return f"{REVIEWS_URL}{review.id}/"


def add_completed_booking(customer, service, days_ago):
    """Make a completed booking the real way, for a slot `days_ago` days ago."""
    start = timezone.now() - timedelta(days=days_ago)
    slot = TimeSlot.objects.create(
        service=service, start_time=start, end_time=start + service.duration
    )
    with patch(
        "bookings.services.timezone.now", return_value=start - timedelta(hours=1)
    ):
        booking = book_time_slot(customer, slot)
    return complete_booking(booking)


def add_review(customer, service, days_ago, rating=5):
    booking = add_completed_booking(customer, service, days_ago)
    return create_review(customer, booking, rating)


def test_anyone_can_list_reviews(api_client, review):
    response = api_client.get(REVIEWS_URL)

    assert response.status_code == 200
    assert [item["id"] for item in response.data["results"]] == [review.id]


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

    assert [item["id"] for item in response.data["results"]] == [second.id, first.id]


def test_listing_reviews_has_no_n_plus_one_queries(api_client, customer, service):
    add_review(customer, service, days_ago=1)
    with CaptureQueriesContext(connection) as one_review:
        api_client.get(REVIEWS_URL)

    for days_ago in range(2, 5):
        add_review(customer, service, days_ago=days_ago)
    with CaptureQueriesContext(connection) as four_reviews:
        response = api_client.get(REVIEWS_URL)

    assert len(response.data["results"]) == 4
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
    assert [item["id"] for item in response.data["results"]] == [newer.id, older.id]


def test_filtering_by_an_unknown_business_gives_an_empty_list(api_client, review):
    response = api_client.get(REVIEWS_URL, {"business": 999999})

    assert response.status_code == 200
    assert response.data["results"] == []


@pytest.mark.parametrize("value", ["abc", "3.5", "1e3"])
def test_a_business_filter_that_is_not_a_whole_number_is_a_400(api_client, value):
    response = api_client.get(REVIEWS_URL, {"business": value})

    assert response.status_code == 400
    assert "business" in response.data["error"]["details"]


# --- Creating a review ---


def post_review(api_client, user, **body):
    api_client.force_authenticate(user)
    return api_client.post(REVIEWS_URL, body, format="json")


def test_customer_can_review_a_completed_booking(
    api_client, customer, completed_booking
):
    response = post_review(
        api_client, customer, booking=completed_booking.id, rating=5, comment="Great"
    )

    assert response.status_code == 201
    review = Review.objects.get(booking=completed_booking)
    assert (review.rating, review.comment) == (5, "Great")
    assert response.data["id"] == review.id
    assert response.data["reviewer"] == "Sara"
    assert "booking" not in response.data


def test_creating_a_review_updates_the_business_average(
    api_client, customer, business, completed_booking
):
    # Only create_review() does this: proof the API goes through the service
    post_review(api_client, customer, booking=completed_booking.id, rating=3)

    business.refresh_from_db()
    assert business.average_rating == Decimal("3.00")


def test_a_comment_is_optional(api_client, customer, completed_booking):
    response = post_review(api_client, customer, booking=completed_booking.id, rating=4)

    assert response.status_code == 201
    assert response.data["comment"] == ""


def test_a_customer_can_review_two_visits_to_the_same_business(
    api_client, customer, business, service
):
    first = add_completed_booking(customer, service, days_ago=3)
    second = add_completed_booking(customer, service, days_ago=2)

    first_response = post_review(api_client, customer, booking=first.id, rating=2)
    second_response = post_review(api_client, customer, booking=second.id, rating=5)

    assert (first_response.status_code, second_response.status_code) == (201, 201)
    business.refresh_from_db()
    assert business.average_rating == Decimal("3.50")


@pytest.mark.parametrize("who, expected", [("anonymous", 401), ("owner", 403)])
def test_only_customers_can_create_a_review(
    api_client, request, completed_booking, who, expected
):
    response = post_review(
        api_client,
        request.getfixturevalue(who),
        booking=completed_booking.id,
        rating=5,
    )

    assert response.status_code == expected
    assert not Review.objects.exists()


def test_another_customers_booking_looks_like_it_does_not_exist(
    api_client, other_customer, completed_booking
):
    response = post_review(
        api_client, other_customer, booking=completed_booking.id, rating=1
    )

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {
                "booking": [
                    f'Invalid pk "{completed_booking.id}" - object does not exist.'
                ]
            },
        }
    }
    assert not Review.objects.exists()


def test_a_booking_that_does_not_exist_gives_the_same_error(api_client, customer):
    response = post_review(api_client, customer, booking=999999, rating=1)

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {"booking": ['Invalid pk "999999" - object does not exist.']},
        }
    }


def test_a_booking_that_is_not_completed_cannot_be_reviewed(
    api_client, customer, booking
):
    response = post_review(api_client, customer, booking=booking.id, rating=5)

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "review_booking_not_completed",
            "message": "Only completed bookings can be reviewed.",
        }
    }
    assert not Review.objects.exists()


def test_a_booking_cannot_be_reviewed_twice(api_client, customer, review):
    response = post_review(api_client, customer, booking=review.booking_id, rating=1)

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "review_already_exists",
            "message": "This booking already has a review.",
        }
    }
    review.refresh_from_db()
    assert review.rating == 4


@pytest.mark.parametrize("rating", [0, 6, "abc", None])
def test_a_rating_must_be_between_1_and_5(
    api_client, customer, completed_booking, rating
):
    response = post_review(
        api_client, customer, booking=completed_booking.id, rating=rating
    )

    assert response.status_code == 400
    assert "rating" in response.data["error"]["details"]
    assert not Review.objects.exists()


@pytest.mark.parametrize("missing", ["booking", "rating"])
def test_booking_and_rating_are_required(
    api_client, customer, completed_booking, missing
):
    body = {"booking": completed_booking.id, "rating": 5}
    del body[missing]

    response = post_review(api_client, customer, **body)

    assert response.status_code == 400
    assert missing in response.data["error"]["details"]


@pytest.mark.parametrize("who", ["anonymous", "customer", "owner"])
def test_the_html_api_page_works_for_everyone(api_client, request, review, who):
    # This page builds a form with the booking choices for whoever may POST.
    # The field must never run its query for an anonymous user
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.get(REVIEWS_URL, HTTP_ACCEPT="text/html")

    assert response.status_code == 200


@pytest.mark.parametrize("who, expected", [("anonymous", 401), ("customer", 405)])
def test_a_review_cannot_be_deleted(api_client, request, review, who, expected):
    # R4: nobody deletes reviews through the API
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.delete(review_url(review))

    assert response.status_code == expected
    assert Review.objects.filter(pk=review.pk).exists()


# --- Editing a review ---


def patch_review(api_client, user, review, **body):
    api_client.force_authenticate(user)
    return api_client.patch(review_url(review), body, format="json")


def test_the_author_can_edit_a_review(api_client, customer, review):
    response = patch_review(api_client, customer, review, rating=2, comment="Bad")

    assert response.status_code == 200
    review.refresh_from_db()
    assert (review.rating, review.comment) == (2, "Bad")
    assert (response.data["rating"], response.data["comment"]) == (2, "Bad")
    assert "booking" not in response.data


def test_editing_a_review_updates_the_business_average(
    api_client, customer, business, review
):
    # Only update_review() does this: proof the API goes through the service
    patch_review(api_client, customer, review, rating=2)

    business.refresh_from_db()
    assert business.average_rating == Decimal("2.00")


@pytest.mark.parametrize(
    "who, expected",
    [("anonymous", 401), ("other_customer", 403), ("owner", 403)],
)
def test_only_the_author_can_edit_a_review(api_client, request, review, who, expected):
    # "owner" is the owner of the reviewed business: they can never edit (R4)
    response = patch_review(api_client, request.getfixturevalue(who), review, rating=1)

    assert response.status_code == expected
    review.refresh_from_db()
    assert review.rating == 4


def test_put_is_not_allowed(api_client, customer, review):
    api_client.force_authenticate(customer)

    response = api_client.put(
        review_url(review), {"rating": 1, "comment": "x"}, format="json"
    )

    assert response.status_code == 405
    review.refresh_from_db()
    assert review.rating == 4


def test_the_booking_of_a_review_cannot_be_changed(
    api_client, customer, service, review
):
    # The customer's own booking, so this is the rule and not the field's check
    other_booking = add_completed_booking(customer, service, days_ago=5)

    response = patch_review(
        api_client, customer, review, booking=other_booking.id, rating=1
    )

    assert response.status_code == 400
    assert response.data == {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {"booking": ["A review's booking cannot be changed."]},
        }
    }
    original_booking_id = review.booking_id
    review.refresh_from_db()
    assert (review.booking_id, review.rating) == (original_booking_id, 4)


def test_an_edit_with_an_unknown_booking_is_also_a_400(api_client, customer, review):
    response = patch_review(api_client, customer, review, booking=999999)

    assert response.status_code == 400
    assert "booking" in response.data["error"]["details"]


def test_an_empty_comment_clears_the_comment(api_client, customer, review):
    response = patch_review(api_client, customer, review, comment="")

    assert response.status_code == 200
    review.refresh_from_db()
    assert (review.comment, review.rating) == ("", 4)


def test_a_null_comment_is_a_400(api_client, customer, review):
    response = patch_review(api_client, customer, review, comment=None)

    assert response.status_code == 400
    assert "comment" in response.data["error"]["details"]
    review.refresh_from_db()
    assert review.comment == "Good"


def test_a_comment_that_is_not_sent_stays_the_same(api_client, customer, review):
    response = patch_review(api_client, customer, review, rating=1)

    assert response.status_code == 200
    review.refresh_from_db()
    assert (review.comment, review.rating) == ("Good", 1)


def test_a_rating_that_is_not_sent_stays_the_same(api_client, customer, review):
    response = patch_review(api_client, customer, review, comment="New")

    assert response.status_code == 200
    review.refresh_from_db()
    assert (review.comment, review.rating) == ("New", 4)


@pytest.mark.parametrize("rating", [0, 6, "abc", None])
def test_an_edit_needs_a_rating_between_1_and_5(
    api_client, customer, business, review, rating
):
    response = patch_review(api_client, customer, review, rating=rating)

    assert response.status_code == 400
    assert "rating" in response.data["error"]["details"]
    review.refresh_from_db()
    business.refresh_from_db()
    assert (review.rating, business.average_rating) == (4, Decimal("4.00"))


@pytest.mark.parametrize("who", ["anonymous", "customer", "other_customer"])
def test_the_html_detail_page_works_for_everyone(api_client, request, review, who):
    api_client.force_authenticate(request.getfixturevalue(who))

    response = api_client.get(review_url(review), HTTP_ACCEPT="text/html")

    assert response.status_code == 200


def test_editing_checks_the_login_before_looking_for_the_review(api_client):
    # 401, not 404: IsAuthenticated runs before the review is even loaded
    response = api_client.patch(f"{REVIEWS_URL}999999/", {"rating": 1}, format="json")

    assert response.status_code == 401
