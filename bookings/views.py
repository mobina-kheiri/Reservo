from rest_framework import mixins, viewsets

from accounts.permissions import IsCustomer
from bookings.serializers import BookingSerializer


class BookingViewSet(mixins.CreateModelMixin, viewsets.GenericViewSet):
    # No queryset yet on purpose: list/retrieve (step 3) must add a scoped
    # get_queryset(), so no booking is ever visible to everyone by default.
    serializer_class = BookingSerializer
    permission_classes = [IsCustomer]
