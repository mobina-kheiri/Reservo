from rest_framework.exceptions import ValidationError

from config.exceptions import exception_handler


def test_unexpected_error_is_not_disguised_as_a_business_error():
    assert exception_handler(RuntimeError("unexpected failure"), {}) is None


def test_serializer_error_keeps_drf_field_details():
    response = exception_handler(ValidationError({"time_slot": ["Invalid value."]}), {})
    assert response.status_code == 400
    assert response.data == {"time_slot": ["Invalid value."]}
