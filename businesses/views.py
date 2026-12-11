from django.db.models import Q
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiExample, extend_schema, extend_schema_view
from rest_framework import viewsets
from rest_framework.decorators import action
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
from businesses.services import (
    close_time_slot,
    delete_business,
    delete_service,
    delete_time_slot,
    reopen_time_slot,
)


@extend_schema_view(
    list=extend_schema(
        tags=["Businesses"],
        summary="List businesses",
        description="Public. Filter by category slug or city, or search names and descriptions.",
    ),
    retrieve=extend_schema(tags=["Businesses"], summary="Get a business"),
    create=extend_schema(
        tags=["Businesses"],
        summary="Create a business",
        description="Business owners only. The logged-in user becomes the owner.",
        examples=[
            OpenApiExample(
                "Business",
                value={
                    "name": "Example Studio",
                    "description": "Appointments by reservation",
                    "city": "Tehran",
                    "category": "beauty-grooming",
                },
                request_only=True,
            )
        ],
    ),
    update=extend_schema(
        tags=["Businesses"],
        summary="Replace a business",
        description="Only its owner can edit it.",
    ),
    partial_update=extend_schema(
        tags=["Businesses"],
        summary="Edit a business",
        description="Only its owner can edit it.",
    ),
    destroy=extend_schema(
        tags=["Businesses"],
        summary="Delete a business",
        description="Only its owner can delete it. Businesses with protected booking history cannot be deleted.",
    ),
)
class BusinessProfileViewSet(OwnerWritePermissionMixin, viewsets.ModelViewSet):
    queryset = BusinessProfile.objects.select_related("category")
    serializer_class = BusinessProfileSerializer
    # Two backends, each with its own job: exact filters, then text search
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = BusinessProfileFilter
    # ?search=: every word must appear in the name or the description
    search_fields = ["name", "description"]

    def perform_destroy(self, instance):
        delete_business(instance)

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


@extend_schema_view(
    list=extend_schema(
        tags=["Categories"],
        summary="List active categories",
        description="Public. Categories are managed by the platform.",
    ),
    retrieve=extend_schema(tags=["Categories"], summary="Get a category by slug"),
)
class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Category.objects.filter(is_active=True)
    serializer_class = CategorySerializer
    permission_classes = [AllowAny]
    lookup_field = "slug"


@extend_schema_view(
    list=extend_schema(
        tags=["Services"],
        summary="List services",
        description="Public users see active services; owners can also see their own inactive services. Filter by business ID.",
    ),
    retrieve=extend_schema(tags=["Services"], summary="Get a service"),
    create=extend_schema(
        tags=["Services"],
        summary="Create a service",
        description="Business owners can create services for their own businesses. Price is in whole toman.",
        examples=[
            OpenApiExample(
                "Service",
                value={
                    "business": 1,
                    "name": "Consultation",
                    "description": "Initial appointment",
                    "duration": "00:30:00",
                    "price": 150000,
                    "is_active": True,
                },
                request_only=True,
            )
        ],
    ),
    update=extend_schema(
        tags=["Services"],
        summary="Replace a service",
        description="Only its owner can edit it.",
    ),
    partial_update=extend_schema(
        tags=["Services"],
        summary="Edit a service",
        description="Only its owner can edit it.",
    ),
    destroy=extend_schema(
        tags=["Services"],
        summary="Delete a service",
        description="Only its owner can delete it. Services with protected booking history cannot be deleted.",
    ),
)
class ServiceViewSet(OwnerWritePermissionMixin, viewsets.ModelViewSet):
    def perform_destroy(self, instance):
        delete_service(instance)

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


@extend_schema_view(
    list=extend_schema(
        tags=["Time slots"],
        summary="List time slots",
        description="Public users see available and booked slots of active services. Owners can also see their own closed slots. Filter by service ID.",
    ),
    retrieve=extend_schema(tags=["Time slots"], summary="Get a time slot"),
    create=extend_schema(
        tags=["Time slots"],
        summary="Create a time slot",
        description="Business owners can create future slots for their own services. The end time comes from the service duration.",
        examples=[
            OpenApiExample(
                "Time slot",
                value={"service": 1, "start_time": "2030-01-15T10:00:00Z"},
                request_only=True,
            )
        ],
    ),
    update=extend_schema(
        tags=["Time slots"],
        summary="Replace a time slot",
        description="Only its owner can edit an unbooked slot. Its service cannot be changed.",
    ),
    partial_update=extend_schema(
        tags=["Time slots"],
        summary="Edit a time slot",
        description="Only its owner can edit an unbooked slot. Its service cannot be changed.",
    ),
    destroy=extend_schema(
        tags=["Time slots"],
        summary="Delete a time slot",
        description="Only its owner can delete a slot without booking history.",
    ),
    close=extend_schema(
        tags=["Time slots"],
        summary="Close a time slot",
        description="The owner can close an available slot.",
        request=None,
    ),
    reopen=extend_schema(
        tags=["Time slots"],
        summary="Reopen a time slot",
        description="The owner can reopen a closed slot.",
        request=None,
    ),
)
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
        delete_time_slot(instance)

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
