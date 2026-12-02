from django.utils import timezone
from rest_framework import serializers

from businesses.models import BusinessProfile, Category, Service, TimeSlot
from businesses.services import create_time_slot, update_service, update_time_slot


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
    def update(self, instance, validated_data):
        return update_service(instance, **validated_data)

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
    def create(self, validated_data):
        return create_time_slot(**validated_data)

    def update(self, instance, validated_data):
        return update_time_slot(instance, **validated_data)

    class Meta:
        model = TimeSlot
        fields = ["id", "service", "start_time", "end_time", "status"]
        read_only_fields = ["end_time", "status"]

    def validate_service(self, service):
        user = self.context["request"].user
        if not service.is_owned_by(user):
            raise serializers.ValidationError("You do not own this service.")
        return service

    def validate_start_time(self, start_time):
        if start_time <= timezone.now():
            raise serializers.ValidationError("Start time must be in the future.")
        return start_time
