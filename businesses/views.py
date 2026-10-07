from rest_framework import viewsets
from rest_framework.permissions import AllowAny

from accounts.permissions import IsBusinessOwner
from businesses.models import BusinessProfile, Category, Service, TimeSlot
from businesses.permissions import IsOwner
from businesses.serializers import (
    BusinessProfileSerializer,
    CategorySerializer,
    ServiceSerializer,
    TimeSlotSerializer,
)


class BusinessProfileViewSet(viewsets.ModelViewSet):
    queryset = BusinessProfile.objects.select_related("category")
    serializer_class = BusinessProfileSerializer

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        if self.action in ("update", "partial_update", "destroy"):
            return [IsBusinessOwner(), IsOwner()]
        return [IsBusinessOwner()]

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Category.objects.filter(is_active=True)
    serializer_class = CategorySerializer
    permission_classes = [AllowAny]
    lookup_field = "slug"


class ServiceViewSet(viewsets.ModelViewSet):
    queryset = Service.objects.select_related("business")
    serializer_class = ServiceSerializer

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        if self.action in ("update", "partial_update", "destroy"):
            return [IsBusinessOwner(), IsOwner()]
        return [IsBusinessOwner()]

    def get_queryset(self):
        queryset = super().get_queryset()
        business_id = self.request.query_params.get("business")
        if business_id:
            queryset = queryset.filter(business_id=business_id)
        return queryset


class TimeSlotViewSet(viewsets.ModelViewSet):
    queryset = TimeSlot.objects.select_related("service__business")
    serializer_class = TimeSlotSerializer
    http_method_names = ["get", "post", "head", "options"]

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        return [IsBusinessOwner()]

    def get_queryset(self):
        queryset = super().get_queryset()
        service_id = self.request.query_params.get("service")
        if service_id:
            queryset = queryset.filter(service_id=service_id)
        return queryset
