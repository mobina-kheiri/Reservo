from rest_framework.permissions import AllowAny

from accounts.permissions import IsBusinessOwner
from businesses.permissions import IsOwner


class OwnerWritePermissionMixin:
    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        if self.action == "create":
            return [IsBusinessOwner()]
        # Fail-closed: update, delete AND any new custom action (close, reopen,
        # ...) need the object's owner unless listed above on purpose.
        return [IsBusinessOwner(), IsOwner()]
