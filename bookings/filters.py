import django_filters

from bookings.models import Review
from businesses.filters import IntegerFilter


class ReviewFilter(django_filters.FilterSet):
    """Query parameters for the review list: ?business=<id>."""

    # Review has no business column: follow the relations to the service's
    business = IntegerFilter(field_name="booking__time_slot__service__business_id")

    class Meta:
        model = Review
        fields = ["business"]
