from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from bookings.exceptions import (
    ReviewAlreadyExistsError,
    ReviewBookingNotCompletedError,
    ReviewOwnershipError,
    ServiceInactiveError,
    SlotAlreadyBookedError,
    SlotStartedError,
    SlotUnavailableError,
)
from bookings.models import Booking, Review
from bookings.services import (
    book_time_slot,
    cancel_booking,
    create_review,
    update_average_rating,
    update_review,
)
from businesses.models import BusinessProfile, Service, TimeSlot

pytestmark = pytest.mark.django_db


def add_review(customer, time_slot, rating, hours_later):
    """Book a new slot of the same service, `hours_later` after `time_slot`, and review it."""
    start = time_slot.start_time + timedelta(hours=hours_later)
    slot = TimeSlot.objects.create(
        service=time_slot.service,
        start_time=start,
        end_time=start + time_slot.service.duration,
    )
    return Review.objects.create(booking=book_time_slot(customer, slot), rating=rating)


def test_booking_marks_the_time_slot_as_booked(customer, time_slot):
    booking = book_time_slot(customer, time_slot)

    assert booking.customer == customer
    assert booking.status == Booking.Status.CONFIRMED
    time_slot.refresh_from_db()
    assert time_slot.status == TimeSlot.Status.BOOKED


@pytest.mark.parametrize("seconds_after_start", [0, 1])
def test_booking_refuses_started_slot(
    customer, time_slot, monkeypatch, seconds_after_start
):
    now = time_slot.start_time + timedelta(seconds=seconds_after_start)
    monkeypatch.setattr("bookings.services.timezone.now", lambda: now)
    with pytest.raises(SlotStartedError, match="already started"):
        book_time_slot(customer, time_slot)
    assert not Booking.objects.exists()
    time_slot.refresh_from_db()
    assert time_slot.status == TimeSlot.Status.AVAILABLE


def test_booking_checks_current_start_time(customer, time_slot):
    start = timezone.now() - timedelta(hours=1)
    TimeSlot.objects.filter(pk=time_slot.pk).update(
        start_time=start, end_time=start + time_slot.service.duration
    )
    with pytest.raises(SlotStartedError, match="already started"):
        book_time_slot(customer, time_slot)
    assert not Booking.objects.exists()


def test_booking_refuses_currently_inactive_service(customer, time_slot):
    # Cache the active service on the caller's object, then disable it in the DB.
    service = time_slot.service
    Service.objects.filter(pk=service.pk).update(is_active=False)
    with pytest.raises(ServiceInactiveError, match="This service is not available"):
        book_time_slot(customer, time_slot)
    assert not Booking.objects.exists()
    time_slot.refresh_from_db()
    assert time_slot.status == TimeSlot.Status.AVAILABLE


def test_double_booking_gives_a_clean_error(customer, time_slot):
    book_time_slot(customer, time_slot)

    with pytest.raises(SlotUnavailableError) as error:
        book_time_slot(customer, time_slot)

    # The locked re-read sees "booked" and stops before the database has to
    assert str(error.value) == "This time slot is not available."
    assert Booking.objects.count() == 1


def test_constraint_still_catches_a_double_booking_on_drifted_data(customer, time_slot):
    # Drift: an active booking exists, but the slot wrongly says "available".
    # The status check passes, so only the database constraint can refuse it.
    book_time_slot(customer, time_slot)
    TimeSlot.objects.filter(pk=time_slot.pk).update(status=TimeSlot.Status.AVAILABLE)

    with pytest.raises(SlotAlreadyBookedError) as error:
        book_time_slot(customer, time_slot)

    assert str(error.value) == "This time slot is already booked."
    assert (
        error.value.__cause__.__cause__.diag.constraint_name
        == "unique_active_booking_per_time_slot"
    )
    assert Booking.objects.count() == 1


def test_unrelated_integrity_failure_is_not_reported_as_double_booking(
    customer, time_slot, monkeypatch
):
    def invalid_save(self, **kwargs):
        # A real PostgreSQL NOT NULL violation after the booking INSERT.
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE businesses_timeslot SET status = NULL WHERE id = %s", [self.pk]
            )

    monkeypatch.setattr(TimeSlot, "save", invalid_save)
    with pytest.raises(IntegrityError) as error:
        book_time_slot(customer, time_slot)

    assert error.value.__cause__.diag.column_name == "status"
    assert not Booking.objects.exists()
    time_slot.refresh_from_db()
    assert time_slot.status == TimeSlot.Status.AVAILABLE


def test_integrity_error_without_database_diagnostics_is_preserved(
    customer, time_slot, monkeypatch
):
    original = IntegrityError("no database diagnostics")

    def broken_save(self, **kwargs):
        raise original

    monkeypatch.setattr(TimeSlot, "save", broken_save)
    with pytest.raises(IntegrityError) as error:
        book_time_slot(customer, time_slot)

    assert error.value is original
    assert not Booking.objects.exists()


def test_nothing_is_saved_if_updating_the_time_slot_fails(
    customer, time_slot, monkeypatch
):
    def broken_save(*args, **kwargs):
        raise RuntimeError("database went away")

    # Patch the class: book_time_slot() loads its own (locked) slot object
    monkeypatch.setattr(TimeSlot, "save", broken_save)

    with pytest.raises(RuntimeError):
        book_time_slot(customer, time_slot)

    assert not Booking.objects.exists()


@pytest.mark.parametrize("slot_fixture", ["closed_time_slot", "booked_time_slot"])
def test_only_an_available_time_slot_can_be_booked(customer, request, slot_fixture):
    # Any caller (API, admin, shell) gets this rule, not only the serializer
    time_slot = request.getfixturevalue(slot_fixture)

    with pytest.raises(SlotUnavailableError) as error:
        book_time_slot(customer, time_slot)

    assert str(error.value) == "This time slot is not available."
    assert not Booking.objects.exists()


def test_average_rating_uses_all_reviews_and_keeps_two_decimals(
    customer, business, time_slot
):
    add_review(customer, time_slot, rating=4, hours_later=1)
    add_review(customer, time_slot, rating=1, hours_later=2)
    add_review(customer, time_slot, rating=5, hours_later=3)

    update_average_rating(business)

    business.refresh_from_db()
    assert business.average_rating == Decimal("3.33")


def test_average_rating_ignores_reviews_of_other_businesses(
    customer, other_owner, category, business, service, time_slot
):
    add_review(customer, time_slot, rating=5, hours_later=1)
    other_business = BusinessProfile.objects.create(
        owner=other_owner, name="Salon Two", category=category
    )
    other_service = Service.objects.create(
        business=other_business,
        name="Shave",
        duration=service.duration,
        price=service.price,
    )
    other_slot = TimeSlot.objects.create(
        service=other_service,
        start_time=time_slot.start_time,
        end_time=time_slot.end_time,
    )
    add_review(customer, other_slot, rating=1, hours_later=1)

    update_average_rating(business)

    business.refresh_from_db()
    assert business.average_rating == Decimal("5.00")


def test_average_rating_is_empty_without_reviews(business):
    update_average_rating(business)

    business.refresh_from_db()
    assert business.average_rating is None


def test_create_review_saves_it_and_updates_the_average(
    customer, business, time_slot, completed_booking
):
    add_review(customer, time_slot, rating=1, hours_later=1)

    review = create_review(customer, completed_booking, 4, "Very good")

    assert review.booking == completed_booking
    assert review.rating == 4
    assert review.comment == "Very good"
    business.refresh_from_db()
    assert business.average_rating == Decimal("2.50")


def test_create_review_locks_the_business_before_saving(customer, completed_booking):
    with CaptureQueriesContext(connection) as queries:
        create_review(customer, completed_booking, 4)

    sql = [query["sql"] for query in queries]
    lock = next(i for i, s in enumerate(sql) if "FOR UPDATE" in s)
    insert = next(i for i, s in enumerate(sql) if 'INSERT INTO "bookings_review"' in s)
    assert "businesses_businessprofile" in sql[lock]
    assert lock < insert


@pytest.mark.parametrize("who", ["other_customer", "owner"])
def test_only_the_customer_of_the_booking_can_review(
    request, business, completed_booking, who
):
    with pytest.raises(ReviewOwnershipError) as error:
        create_review(request.getfixturevalue(who), completed_booking, 5)

    assert str(error.value) == "You can only review your own bookings."
    assert not Review.objects.exists()
    business.refresh_from_db()
    assert business.average_rating is None


def test_confirmed_booking_cannot_be_reviewed(customer, booking):
    with pytest.raises(ReviewBookingNotCompletedError) as error:
        create_review(customer, booking, 5)

    assert str(error.value) == "Only completed bookings can be reviewed."
    assert not Review.objects.exists()


def test_cancelled_booking_cannot_be_reviewed(customer, booking):
    cancel_booking(booking, customer)

    with pytest.raises(ReviewBookingNotCompletedError) as error:
        create_review(customer, booking, 5)

    assert str(error.value) == "Only completed bookings can be reviewed."
    assert not Review.objects.exists()


def test_second_review_gives_a_clean_error_and_changes_nothing(
    customer, business, completed_booking
):
    create_review(customer, completed_booking, 5)

    with pytest.raises(ReviewAlreadyExistsError) as error:
        create_review(customer, completed_booking, 1)

    assert str(error.value) == "This booking already has a review."
    assert Review.objects.get().rating == 5
    business.refresh_from_db()
    assert business.average_rating == Decimal("5.00")


def test_no_review_is_saved_if_updating_the_average_fails(
    customer, completed_booking, monkeypatch
):
    def broken_update(business):
        raise RuntimeError("database went away")

    monkeypatch.setattr("bookings.services.update_average_rating", broken_update)

    with pytest.raises(RuntimeError):
        create_review(customer, completed_booking, 5)

    assert not Review.objects.exists()


def test_update_review_changes_the_rating_and_the_average(
    customer, business, time_slot, review
):
    add_review(customer, time_slot, rating=1, hours_later=1)

    update_review(review, rating=5)

    review.refresh_from_db()
    assert review.rating == 5
    assert review.comment == "Good"
    business.refresh_from_db()
    assert business.average_rating == Decimal("3.00")


def test_update_review_can_change_only_the_comment(business, review):
    update_review(review, comment="Changed my mind")

    review.refresh_from_db()
    assert review.comment == "Changed my mind"
    assert review.rating == 4
    business.refresh_from_db()
    assert business.average_rating == Decimal("4.00")


def test_update_review_can_empty_the_comment(review):
    update_review(review, comment="")

    review.refresh_from_db()
    assert review.comment == ""


def test_update_review_changes_updated_at(review):
    first_saved_at = review.updated_at

    update_review(review, rating=5)

    review.refresh_from_db()
    assert review.updated_at > first_saved_at


def test_update_review_keeps_an_edit_made_while_it_waited(review):
    # Same order as two requests: both read the review, then edit one by one
    first_request = Review.objects.get(pk=review.pk)
    second_request = Review.objects.get(pk=review.pk)

    update_review(first_request, rating=1)
    update_review(second_request, comment="New comment")

    review.refresh_from_db()
    assert review.rating == 1
    assert review.comment == "New comment"


def test_update_review_locks_the_business_before_saving(review):
    with CaptureQueriesContext(connection) as queries:
        update_review(review, rating=5)

    sql = [query["sql"] for query in queries]
    lock = next(i for i, s in enumerate(sql) if "FOR UPDATE" in s)
    update = next(i for i, s in enumerate(sql) if 'UPDATE "bookings_review"' in s)
    assert "businesses_businessprofile" in sql[lock]
    assert lock < update


def test_review_is_not_changed_if_updating_the_average_fails(review, monkeypatch):
    def broken_update(business):
        raise RuntimeError("database went away")

    monkeypatch.setattr("bookings.services.update_average_rating", broken_update)

    with pytest.raises(RuntimeError):
        update_review(review, rating=1)

    review.refresh_from_db()
    assert review.rating == 4
