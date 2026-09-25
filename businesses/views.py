from rest_framework import viewsets
from rest_framework.permissions import AllowAny

from accounts.permissions import IsBusinessOwner
from businesses.models import BusinessProfile, Category
from businesses.permissions import IsOwner
from businesses.serializers import BusinessProfileSerializer, CategorySerializer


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
