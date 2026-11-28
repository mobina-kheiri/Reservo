import pytest
from rest_framework.exceptions import ValidationError

from bookings.exceptions import (
    ReviewAlreadyExistsError,
    ReviewBookingNotCompletedError,
    ReviewOwnershipError,
)
from config.exceptions import exception_handler


@pytest.mark.parametrize(
    "error_type,code,message",
    [
        (
            ReviewOwnershipError,
            "review_ownership",
            "You can only review your own bookings.",
        ),
        (
            ReviewBookingNotCompletedError,
            "review_booking_not_completed",
            "Only completed bookings can be reviewed.",
        ),
        (
            ReviewAlreadyExistsError,
            "review_already_exists",
            "This booking already has a review.",
        ),
    ],
)
def test_review_errors_have_business_response(error_type, code, message):
    response = exception_handler(error_type(), {})
    assert response.status_code == 400
    assert response.data == {"error": {"code": code, "message": message}}


def test_unexpected_error_is_not_disguised_as_a_business_error():
    assert exception_handler(RuntimeError("unexpected failure"), {}) is None


def test_serializer_error_keeps_drf_field_details():
    response = exception_handler(ValidationError({"time_slot": ["Invalid value."]}), {})
    assert response.status_code == 400
    assert response.data == {"time_slot": ["Invalid value."]}
