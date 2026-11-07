from django.db.models import ProtectedError, Q
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from businesses.filters import ServiceFilter, TimeSlotFilter
from businesses.mixins import OwnerWritePermissionMixin
from businesses.models import BusinessProfile, Category, Service, TimeSlot
from businesses.serializers import (
    BusinessProfileSerializer,
    CategorySerializer,
    ServiceSerializer,
    TimeSlotSerializer,
)
from businesses.services import close_time_slot, reopen_time_slot


class BusinessProfileViewSet(OwnerWritePermissionMixin, viewsets.ModelViewSet):
    queryset = BusinessProfile.objects.select_related("category")
    serializer_class = BusinessProfileSerializer

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Category.objects.filter(is_active=True)
    serializer_class = CategorySerializer
    permission_classes = [AllowAny]
    lookup_field = "slug"


class ServiceViewSet(OwnerWritePermissionMixin, viewsets.ModelViewSet):
    queryset = Service.objects.select_related("business")
    serializer_class = ServiceSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = ServiceFilter


class TimeSlotViewSet(OwnerWritePermissionMixin, viewsets.ModelViewSet):
    queryset = TimeSlot.objects.select_related("service__business")
    serializer_class = TimeSlotSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_class = TimeSlotFilter

    def get_queryset(self):
        # Who may see what (D4). Filters the client asks for (?service=)
        # come later, from TimeSlotFilter: they must never decide access.
        queryset = super().get_queryset()
        user = self.request.user

        public_statuses = Q(
            status__in=[
                TimeSlot.Status.AVAILABLE,
                TimeSlot.Status.BOOKED,
            ]
        )

        if user.is_authenticated:
            queryset = queryset.filter(
                public_statuses | Q(service__business__owner=user)
            )
        else:
            queryset = queryset.filter(public_statuses)

        return queryset

    def perform_destroy(self, instance):
        if instance.status == TimeSlot.Status.BOOKED:
            raise ValidationError("A booked time slot cannot be deleted.")
        try:
            instance.delete()
        except ProtectedError as exc:
            raise ValidationError(
                "This time slot has booking history and cannot be deleted."
            ) from exc

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        time_slot = self.get_object()
        close_time_slot(time_slot)
        return Response(self.get_serializer(time_slot).data)

    @action(detail=True, methods=["post"])
    def reopen(self, request, pk=None):
        time_slot = self.get_object()
        reopen_time_slot(time_slot)
        return Response(self.get_serializer(time_slot).data)
