from django.utils import timezone
from rest_framework import serializers

from businesses.models import BusinessProfile, Category, Service, TimeSlot


class BusinessProfileSerializer(serializers.ModelSerializer):
    category = serializers.SlugRelatedField(
        slug_field="slug",
        queryset=Category.objects.filter(is_active=True),
    )

    class Meta:
        model = BusinessProfile
        fields = ["id", "name", "description", "city", "category", "average_rating"]


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "slug", "description"]


class ServiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Service
        fields = [
            "id",
            "business",
            "name",
            "description",
            "duration",
            "price",
            "is_active",
        ]

    def validate_business(self, business):
        user = self.context["request"].user
        if not business.is_owned_by(user):
            raise serializers.ValidationError("You do not own this business.")
        return business


class TimeSlotSerializer(serializers.ModelSerializer):
    class Meta:
        model = TimeSlot
        fields = ["id", "service", "start_time", "end_time", "is_booked"]
        read_only_fields = ["end_time", "is_booked"]

    def validate_service(self, service):
        user = self.context["request"].user
        if not service.is_owned_by(user):
            raise serializers.ValidationError("You do not own this service.")
        return service

    def validate_start_time(self, start_time):
        if start_time <= timezone.now():
            raise serializers.ValidationError("Start time must be in the future.")
        return start_time

    def validate(self, attrs):
        attrs["end_time"] = attrs["start_time"] + attrs["service"].duration
        return attrs
