from django.contrib import admin, messages
from django.db import router, transaction
from django.http import HttpResponseRedirect

from businesses.exceptions import TimeSlotError
from businesses.models import BusinessProfile, Category, Service, TimeSlot
from businesses.services import (
    create_time_slot,
    delete_time_slot,
    update_service,
    update_time_slot,
)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(BusinessProfile)
class BusinessProfileAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "category", "city", "average_rating")
    list_filter = ("category", "city")
    search_fields = ("name", "city", "owner__email")


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ("name", "business", "duration", "price", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "business__name")

    def save_model(self, request, obj, form, change):
        if not change:
            super().save_model(request, obj, form, change)
            return
        changes = {field: form.cleaned_data[field] for field in form.changed_data}
        update_service(obj, **changes)
        # Admin still uses its form instance for logging and the response.
        obj.refresh_from_db()


@admin.register(TimeSlot)
class TimeSlotAdmin(admin.ModelAdmin):
    list_display = ("service", "start_time", "end_time", "status")
    list_filter = ("status",)
    search_fields = ("service__name", "service__business__name")
    list_select_related = ("service",)
    readonly_fields = ("end_time", "status")

    def save_model(self, request, obj, form, change):
        if change:
            changes = {field: form.cleaned_data[field] for field in form.changed_data}
            saved = update_time_slot(obj, **changes)
        else:
            saved = create_time_slot(
                form.cleaned_data["service"], form.cleaned_data["start_time"]
            )
        obj.pk = saved.pk
        obj._state.adding = False
        obj._state.db = saved._state.db
        obj.refresh_from_db()

    def delete_model(self, request, obj):
        delete_time_slot(obj)

    def delete_queryset(self, request, queryset):
        # One failed deletion rolls back the whole selected batch.
        with transaction.atomic(using=router.db_for_write(self.model)):
            for slot in queryset.order_by("pk"):
                delete_time_slot(slot)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        except TimeSlotError as error:
            self.message_user(request, str(error), level=messages.ERROR)
            return HttpResponseRedirect(request.path)

    def delete_view(self, request, object_id, extra_context=None):
        try:
            return super().delete_view(request, object_id, extra_context)
        except TimeSlotError as error:
            self.message_user(request, str(error), level=messages.ERROR)
            return HttpResponseRedirect(request.path)

    def response_action(self, request, queryset, *args, **kwargs):
        try:
            # Include Django's deletion log entries in the batch transaction.
            with transaction.atomic(using=router.db_for_write(self.model)):
                return super().response_action(request, queryset, *args, **kwargs)
        except TimeSlotError as error:
            self.message_user(request, str(error), level=messages.ERROR)
            return HttpResponseRedirect(request.path)
