from django.contrib import admin, messages
from rest_framework.exceptions import ValidationError

from bookings.models import Booking
from bookings.services import cancel_booking, complete_booking


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    """Read-only: every change goes through the service functions (Decision 4)."""

    list_display = (
        "id",
        "customer",
        "business_name",
        "start_time",
        "status",
        "cancelled_at",
    )
    list_filter = ("status",)
    search_fields = ("customer__email", "time_slot__service__business__name")
    list_select_related = ("customer", "time_slot__service__business")
    actions = ["cancel_selected", "complete_selected"]

    @admin.display(description="Business")
    def business_name(self, booking):
        return booking.time_slot.service.business.name

    @admin.display(description="Start time")
    def start_time(self, booking):
        return booking.time_slot.start_time

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="Cancel selected bookings")
    def cancel_selected(self, request, queryset):
        done, skipped = 0, []
        for booking in queryset:
            try:
                cancel_booking(booking, request.user)
                done += 1
            except ValidationError as error:
                skipped.append(f"#{booking.id}: {error.detail[0]}")
        self._report(request, "cancelled", done, skipped)

    @admin.action(description="Complete selected bookings")
    def complete_selected(self, request, queryset):
        completed = 0
        skipped = []

        for booking in queryset:
            try:
                complete_booking(booking)
            except ValidationError as exc:
                skipped.append(f"#{booking.pk}: {exc.detail[0]}")
            else:
                completed += 1

        self._report(request, "completed", completed, skipped)

    def _report(self, request, verb, done, skipped):
        self.message_user(request, f"{done} booking(s) {verb}.")
        if skipped:
            self.message_user(
                request,
                f"{len(skipped)} skipped. " + " ".join(skipped),
                level=messages.WARNING,
            )
