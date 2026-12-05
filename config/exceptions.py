from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler
from rest_framework.views import set_rollback

from bookings.exceptions import BookingError, ReviewError
from businesses.exceptions import ParentDeletionError, SlotNotFoundError, TimeSlotError


def exception_handler(exc, context):
    if isinstance(exc, (BookingError, ReviewError, TimeSlotError, ParentDeletionError)):
        set_rollback()
        return Response(
            {"error": {"code": exc.code, "message": str(exc)}},
            status=(
                status.HTTP_404_NOT_FOUND
                if isinstance(exc, SlotNotFoundError)
                else status.HTTP_400_BAD_REQUEST
            ),
        )
    response = drf_exception_handler(exc, context)
    if response is None:
        return None
    if isinstance(exc, ValidationError):
        error = {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": response.data,
        }
    else:
        detail = (
            response.data.get("detail") if isinstance(response.data, dict) else None
        )
        error = {
            "code": getattr(
                exc,
                "default_code",
                {403: "permission_denied", 404: "not_found"}.get(
                    response.status_code, "api_error"
                ),
            ),
            "message": str(detail)
            if detail is not None
            else "The request could not be completed.",
        }
        if isinstance(response.data, dict) and set(response.data) != {"detail"}:
            error["details"] = response.data
    response.data = {"error": error}
    return response
