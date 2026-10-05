from django.contrib import admin

from businesses.models import BusinessProfile, Category, Service, TimeSlot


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


@admin.register(TimeSlot)
class TimeSlotAdmin(admin.ModelAdmin):
    list_display = ("service", "start_time", "end_time", "is_booked")
    list_filter = ("is_booked",)
    search_fields = ("service__name", "service__business__name")
    list_select_related = ("service",)
