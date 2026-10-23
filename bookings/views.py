from django.db.models import Q
from rest_framework import mixins, viewsets
from rest_framework.permissions import IsAuthenticated

from accounts.permissions import IsCustomer
from bookings.models import Booking
from bookings.serializers import BookingSerializer


class BookingViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = BookingSerializer

    def get_permissions(self):
        if self.action == "create":
            return [IsCustomer()]
        # Everything else: logged in, and get_queryset() decides what you see
        return [IsAuthenticated()]

    def get_queryset(self):
        user = self.request.user
        return Booking.objects.filter(
            Q(customer=user) | Q(time_slot__service__business__owner=user)
        ).select_related(
            "customer",
            "time_slot__service__business",
        )
