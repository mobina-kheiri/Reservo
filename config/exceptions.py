from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from bookings.exceptions import BookingError, ReviewError


def exception_handler(exc, context):
    if isinstance(exc, (BookingError, ReviewError)):
        return Response(
            {"error": {"code": exc.code, "message": str(exc)}},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return drf_exception_handler(exc, context)
