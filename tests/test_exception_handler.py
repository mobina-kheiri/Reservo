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
    assert response.data == {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {"time_slot": ["Invalid value."]},
        }
    }


@pytest.mark.parametrize(
    "error_type,args,status_code,code",
    [
        ("AuthenticationFailed", (), 401, "authentication_failed"),
        ("NotAuthenticated", (), 401, "not_authenticated"),
        ("PermissionDenied", (), 403, "permission_denied"),
        ("NotFound", (), 404, "not_found"),
        ("ParseError", (), 400, "parse_error"),
        ("MethodNotAllowed", ("PUT",), 405, "method_not_allowed"),
        ("UnsupportedMediaType", ("text/plain",), 415, "unsupported_media_type"),
        ("Throttled", (), 429, "throttled"),
    ],
)
def test_expected_api_errors_keep_status(error_type, args, status_code, code):
    from rest_framework import exceptions

    error = getattr(exceptions, error_type)(*args)
    response = exception_handler(error, {})
    assert response.status_code == status_code
    assert response.data == {"error": {"code": code, "message": str(error.detail)}}


def test_throttle_retry_header_is_preserved():
    from rest_framework.exceptions import Throttled

    response = exception_handler(Throttled(wait=9), {})
    assert response.status_code == 429
    assert response["Retry-After"] == "9"


def test_authentication_header_is_preserved():
    from rest_framework.exceptions import NotAuthenticated

    error = NotAuthenticated()
    error.auth_header = 'Bearer realm="api"'
    response = exception_handler(error, {})
    assert response["WWW-Authenticate"] == 'Bearer realm="api"'


@pytest.mark.parametrize(
    "kind,code", [("not_found", "not_found"), ("permission", "permission_denied")]
)
def test_django_errors_use_expected_api_codes(kind, code):
    from django.core.exceptions import PermissionDenied
    from django.http import Http404

    response = exception_handler(
        Http404() if kind == "not_found" else PermissionDenied(), {}
    )
    assert response.status_code == (404 if kind == "not_found" else 403)
    assert response.data["error"]["code"] == code


def test_nested_validation_details_are_preserved():
    details = {
        "items": [{"rating": ["Invalid rating."]}],
        "non_field_errors": ["Invalid combination."],
    }
    response = exception_handler(ValidationError(details), {})
    assert response.data == {
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": details,
        }
    }


@pytest.mark.django_db
def test_business_error_marks_atomic_request_for_rollback(monkeypatch):
    from django.db import connection, transaction

    from businesses.exceptions import SlotCloseNotAllowedError
    from businesses.models import Category

    monkeypatch.setitem(connection.settings_dict, "ATOMIC_REQUESTS", True)
    with transaction.atomic():
        Category.objects.create(name="Rollback test", slug="rollback-test")
        response = exception_handler(SlotCloseNotAllowedError(), {})
        assert response.status_code == 400
    assert not Category.objects.filter(slug="rollback-test").exists()


def test_unknown_api_route_uses_error_envelope(client, settings):
    settings.DEBUG = False
    response = client.get("/api/v1/does-not-exist/")
    assert response.status_code == 404
    assert response.json() == {"error": {"code": "not_found", "message": "Not found."}}


def test_unexpected_api_failure_is_generic(client, settings, monkeypatch):
    from bookings.views import ReviewViewSet

    def fail(*args, **kwargs):
        raise RuntimeError("private database details")

    settings.DEBUG = False
    client.raise_request_exception = False
    monkeypatch.setattr(ReviewViewSet, "list", fail)
    response = client.get("/api/v1/reviews/")
    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "server_error", "message": "An unexpected error occurred."}
    }
    assert b"private database details" not in response.content


def test_missing_slot_business_error_returns_404():
    from businesses.exceptions import SlotNotFoundError

    response = exception_handler(SlotNotFoundError(), {})
    assert response.status_code == 404
    assert response.data == {
        "error": {"code": "slot_not_found", "message": "This time slot does not exist."}
    }
