from django.utils import timezone
from rest_framework import serializers

from bookings.models import Booking
from bookings.services import book_time_slot
from businesses.models import TimeSlot


class BookingSerializer(serializers.ModelSerializer):
    time_slot = serializers.PrimaryKeyRelatedField(
        queryset=TimeSlot.objects.select_related("service")
    )

    class Meta:
        model = Booking
        fields = ["id", "time_slot", "status", "created_at", "cancelled_at"]
        read_only_fields = ["status", "created_at", "cancelled_at"]

    def validate_time_slot(self, time_slot):
        if time_slot.is_booked:
            raise serializers.ValidationError("This time slot is already booked.")
        if time_slot.start_time <= timezone.now():
            raise serializers.ValidationError("This time slot has already started.")
        if not time_slot.service.is_active:
            raise serializers.ValidationError("This service is not available.")
        return time_slot

    def create(self, validated_data):
        customer = self.context["request"].user
        return book_time_slot(customer, validated_data["time_slot"])
