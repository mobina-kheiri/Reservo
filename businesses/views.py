from rest_framework import viewsets
from rest_framework.permissions import AllowAny

from accounts.permissions import IsBusinessOwner
from businesses.models import BusinessProfile
from businesses.serializers import BusinessProfileSerializer


class BusinessProfileViewSet(viewsets.ModelViewSet):
    queryset = BusinessProfile.objects.select_related("category")
    serializer_class = BusinessProfileSerializer
    # update and delete stay off until the owner-only rule exists
    http_method_names = ["get", "post", "head", "options"]

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        return [IsBusinessOwner()]

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)
