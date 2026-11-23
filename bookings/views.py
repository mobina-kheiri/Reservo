from django.db.models import Q
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from accounts.permissions import IsBusinessOwner, IsCustomer
from bookings.filters import ReviewFilter
from bookings.models import Booking, Review
from bookings.serializers import BookingSerializer, ReviewSerializer
from bookings.services import cancel_booking, complete_booking
from businesses.permissions import IsOwner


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
        if self.action == "complete":
            # The customer can see the booking, but only its business owner
            # may complete it (403, not 404: they know it exists)
            return [IsBusinessOwner(), IsOwner()]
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

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        # get_object() uses get_queryset(): strangers get a 404 here
        booking = self.get_object()
        booking = cancel_booking(booking, request.user)
        return Response(self.get_serializer(booking).data)

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        # get_object() also runs IsOwner.has_object_permission()
        booking = self.get_object()
        booking = complete_booking(booking)
        return Response(self.get_serializer(booking).data)


class ReviewViewSet(
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    # Reviews are public (R6): no get_queryset() scoping, unlike bookings
    queryset = Review.objects.select_related("booking__customer")
    serializer_class = ReviewSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = ReviewFilter
    # No "put": an edit changes only the fields it sends
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        if self.action == "create":
            return [IsCustomer()]
        if self.action == "partial_update":
            # 403, not 404: reviews are public, so everyone knows it exists
            return [IsAuthenticated(), IsOwner()]
        # Fail closed: anything added later must at least require a login
        return [IsAuthenticated()]
