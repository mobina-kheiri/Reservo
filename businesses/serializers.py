from django.utils import timezone
from rest_framework import serializers

from businesses.models import BusinessProfile, Category, Service, TimeSlot
from businesses.services import create_time_slot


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
    def create(self, validated_data):
        return create_time_slot(**validated_data)

    class Meta:
        model = TimeSlot
        fields = ["id", "service", "start_time", "end_time", "status"]
        read_only_fields = ["end_time", "status"]

    def validate_service(self, service):
        if self.instance and service.id != self.instance.service_id:
            raise serializers.ValidationError(
                "The service of a time slot cannot be changed."
            )
        user = self.context["request"].user
        if not service.is_owned_by(user):
            raise serializers.ValidationError("You do not own this service.")
        return service

    def validate_start_time(self, start_time):
        if start_time <= timezone.now():
            raise serializers.ValidationError("Start time must be in the future.")
        return start_time

    def validate(self, attrs):
        if self.instance is None:
            # Creation rules are enforced by create_time_slot for every caller.
            return attrs
        if self.instance and self.instance.status == TimeSlot.Status.BOOKED:
            raise serializers.ValidationError("A booked time slot cannot be changed.")
        if "start_time" in attrs:
            start_time = attrs["start_time"]
            service = attrs.get(
                "service", self.instance.service if self.instance else None
            )

            end_time = start_time + service.duration

            overlapping = TimeSlot.objects.filter(
                service=service,
                start_time__lt=end_time,
                end_time__gt=start_time,
            )
            if self.instance:
                overlapping = overlapping.exclude(pk=self.instance.pk)
            if overlapping.exists():
                raise serializers.ValidationError(
                    "This time overlaps another time slot of the same service."
                )

            attrs["end_time"] = end_time
        return attrs
