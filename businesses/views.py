from django.db.models import ProtectedError, Q
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.filters import SearchFilter
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from businesses.filters import BusinessProfileFilter, ServiceFilter, TimeSlotFilter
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
    # Two backends, each with its own job: exact filters, then text search
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = BusinessProfileFilter
    # ?search=: every word must appear in the name or the description
    search_fields = ["name", "description"]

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

    def get_queryset(self):
        queryset = super().get_queryset()
        user = self.request.user

        if user.is_authenticated:
            return queryset.filter(Q(is_active=True) | Q(business__owner=user))

        return queryset.filter(is_active=True)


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

        # The public sees a slot only if it is open or taken AND its service
        # is active. Inside one Q(...), the conditions are joined with AND
        publicly_visible = Q(
            status__in=[
                TimeSlot.Status.AVAILABLE,
                TimeSlot.Status.BOOKED,
            ],
            service__is_active=True,
        )

        if user.is_authenticated:
            queryset = queryset.filter(
                publicly_visible | Q(service__business__owner=user)
            )
        else:
            queryset = queryset.filter(publicly_visible)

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
        time_slot = close_time_slot(time_slot)
        return Response(self.get_serializer(time_slot).data)

    @action(detail=True, methods=["post"])
    def reopen(self, request, pk=None):
        time_slot = self.get_object()
        time_slot = reopen_time_slot(time_slot)
        return Response(self.get_serializer(time_slot).data)
