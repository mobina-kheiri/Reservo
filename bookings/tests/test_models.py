import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from bookings.models import Booking, Review
from businesses.models import TimeSlot

pytestmark = pytest.mark.django_db

CONSTRAINT = "unique_active_booking_per_time_slot"
RATING_CONSTRAINT = "review_rating_between_1_and_5"
ONE_REVIEW_CONSTRAINT = "bookings_review_booking_id_key"


def test_new_booking_is_confirmed(customer, time_slot):
    booking = Booking.objects.create(customer=customer, time_slot=time_slot)

    assert booking.status == Booking.Status.CONFIRMED
    assert booking.created_at is not None
    assert booking.cancelled_at is None
    assert booking.cancelled_by is None


def test_second_active_booking_for_the_same_slot_is_refused(customer, time_slot):
    Booking.objects.create(customer=customer, time_slot=time_slot)

    with pytest.raises(IntegrityError, match=CONSTRAINT), transaction.atomic():
        Booking.objects.create(customer=customer, time_slot=time_slot)

    assert Booking.objects.count() == 1


def test_slot_can_be_booked_again_after_a_cancellation(customer, time_slot):
    Booking.objects.create(
        customer=customer, time_slot=time_slot, status=Booking.Status.CANCELLED
    )

    Booking.objects.create(customer=customer, time_slot=time_slot)

    assert Booking.objects.filter(time_slot=time_slot).count() == 2


def test_completed_booking_still_holds_the_slot(customer, time_slot):
    Booking.objects.create(
        customer=customer, time_slot=time_slot, status=Booking.Status.COMPLETED
    )

    with pytest.raises(IntegrityError, match=CONSTRAINT), transaction.atomic():
        Booking.objects.create(customer=customer, time_slot=time_slot)

    assert Booking.objects.count() == 1


def test_slot_with_a_booking_cannot_be_deleted(customer, time_slot):
    Booking.objects.create(
        customer=customer, time_slot=time_slot, status=Booking.Status.CANCELLED
    )

    with pytest.raises(ProtectedError):
        time_slot.delete()

    assert TimeSlot.objects.filter(pk=time_slot.pk).exists()


# The "only completed bookings" rule is not here: it belongs to create_review()
# (build step 2). The model only knows about one booking and its rating.
def test_new_review_keeps_its_data(booking):
    review = Review.objects.create(booking=booking, rating=4)

    assert booking.review == review
    assert review.comment == ""
    assert review.created_at is not None
    assert review.updated_at is not None


@pytest.mark.parametrize("rating", [1, 5])
def test_lowest_and_highest_ratings_are_accepted(booking, rating):
    review = Review.objects.create(booking=booking, rating=rating)

    review.refresh_from_db()
    assert review.rating == rating


@pytest.mark.parametrize("rating", [0, 6])
def test_database_refuses_a_rating_outside_1_to_5(booking, rating):
    with pytest.raises(IntegrityError, match=RATING_CONSTRAINT), transaction.atomic():
        Review.objects.create(booking=booking, rating=rating)

    assert Review.objects.count() == 0


def test_database_refuses_a_bad_rating_from_queryset_update(booking):
    review = Review.objects.create(booking=booking, rating=5)

    # update() skips validators and save(), but not the database
    with pytest.raises(IntegrityError, match=RATING_CONSTRAINT), transaction.atomic():
        Review.objects.filter(pk=review.pk).update(rating=7)

    review.refresh_from_db()
    assert review.rating == 5


@pytest.mark.parametrize("rating", [0, 6])
def test_validators_refuse_a_rating_outside_1_to_5(booking, rating):
    review = Review(booking=booking, rating=rating)

    with pytest.raises(ValidationError) as error:
        review.full_clean()

    assert "rating" in error.value.message_dict


def test_second_review_for_the_same_booking_is_refused(booking):
    Review.objects.create(booking=booking, rating=5)

    with (
        pytest.raises(IntegrityError, match=ONE_REVIEW_CONSTRAINT),
        transaction.atomic(),
    ):
        Review.objects.create(booking=booking, rating=1)

    assert Review.objects.count() == 1


def test_booking_with_a_review_cannot_be_deleted(booking):
    Review.objects.create(booking=booking, rating=5)

    with pytest.raises(ProtectedError):
        booking.delete()

    assert Booking.objects.filter(pk=booking.pk).exists()


def test_review_is_owned_only_by_the_customer_of_the_booking(
    booking, customer, other_customer, owner
):
    review = Review.objects.create(booking=booking, rating=5)

    assert review.is_owned_by(customer)
    assert not review.is_owned_by(other_customer)
    assert not review.is_owned_by(owner)
