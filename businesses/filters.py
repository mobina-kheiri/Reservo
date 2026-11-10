import django_filters
from django import forms

from businesses.models import BusinessProfile, Service, TimeSlot


class IntegerFilter(django_filters.NumberFilter):
    """A NumberFilter that accepts whole numbers only.

    NumberFilter checks values with a DecimalField, so "3.5" passes and the
    database query cuts it to 3: a silently wrong answer. IntegerField refuses
    "3.5" and "1e3" with a 400 "Enter a whole number.".
    """

    field_class = forms.IntegerField


class BusinessProfileFilter(django_filters.FilterSet):
    """Query parameters for the business list: ?category=<slug>&city=<name>.

    Text search (?search=) is not here: SearchFilter in the viewset does it.
    """

    # The API shows categories by slug, so the filter takes the slug too
    category = django_filters.CharFilter(field_name="category__slug")
    # City is free text: match the whole name, ignoring upper and lower case
    city = django_filters.CharFilter(field_name="city", lookup_expr="iexact")

    class Meta:
        model = BusinessProfile
        fields = ["category", "city"]


class ServiceFilter(django_filters.FilterSet):
    """Query parameters for the service list: ?business=<id>."""

    # Not the default ModelChoiceFilter: an unknown id gives an empty list
    # (no extra query, no "this id exists" hint), "abc" gives a 400
    business = IntegerFilter(field_name="business_id")

    class Meta:
        model = Service
        fields = ["business"]


class TimeSlotFilter(django_filters.FilterSet):
    """Query parameters for the time-slot list: ?service=<id>."""

    service = IntegerFilter(field_name="service_id")

    class Meta:
        model = TimeSlot
        fields = ["service"]
