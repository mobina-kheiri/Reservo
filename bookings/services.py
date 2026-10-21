from django.db import IntegrityError, transaction
from rest_framework.exceptions import ValidationError

from bookings.models import Booking


def book_time_slot(customer, time_slot):
    """Create a booking and mark its time slot as booked, together."""
    try:
        with transaction.atomic():
            booking = Booking.objects.create(customer=customer, time_slot=time_slot)
            time_slot.is_booked = True
            time_slot.save(update_fields=["is_booked"])
    except IntegrityError as exc:
        raise ValidationError("This time slot is already booked.") from exc
    return booking
