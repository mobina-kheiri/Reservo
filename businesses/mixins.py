from rest_framework.permissions import AllowAny

from accounts.permissions import IsBusinessOwner
from businesses.permissions import IsOwner


class OwnerWritePermissionMixin:
    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        if self.action in ("update", "partial_update", "destroy"):
            return [IsBusinessOwner(), IsOwner()]
        return [IsBusinessOwner()]
