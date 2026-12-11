from django.utils import timezone
from rest_framework import serializers

from bookings.models import Booking, Review
from bookings.services import book_time_slot, create_review, update_review
from businesses.models import TimeSlot


class BookingSerializer(serializers.ModelSerializer):
    # Closed slots and slots of inactive services are invisible for booking too
    # (D4): "object does not exist"
    time_slot = serializers.PrimaryKeyRelatedField(
        queryset=TimeSlot.objects.select_related("service")
        .exclude(status=TimeSlot.Status.CLOSED)
        .filter(service__is_active=True)
    )
    service_name = serializers.CharField(
        source="time_slot.service.name", read_only=True
    )
    business_name = serializers.CharField(
        source="time_slot.service.business.name", read_only=True
    )
    start_time = serializers.DateTimeField(
        source="time_slot.start_time", read_only=True
    )
    end_time = serializers.DateTimeField(source="time_slot.end_time", read_only=True)
    # Owners see only the customer's name, no contact details (data minimization)
    customer_name = serializers.CharField(
        source="customer.get_full_name", read_only=True
    )
    cancelled_by = serializers.SerializerMethodField()

    class Meta:
        model = Booking
        fields = [
            "id",
            "time_slot",
            "service_name",
            "business_name",
            "start_time",
            "end_time",
            "customer_name",
            "status",
            "created_at",
            "cancelled_at",
            "cancelled_by",
        ]
        read_only_fields = ["status", "created_at", "cancelled_at"]

    def validate_time_slot(self, time_slot):
        if time_slot.status == TimeSlot.Status.BOOKED:
            raise serializers.ValidationError("This time slot is already booked.")
        if time_slot.status != TimeSlot.Status.AVAILABLE:
            # Second layer: only "available" can ever be booked
            raise serializers.ValidationError("This time slot is not available.")
        if time_slot.start_time <= timezone.now():
            raise serializers.ValidationError("This time slot has already started.")
        if not time_slot.service.is_active:
            raise serializers.ValidationError("This service is not available.")
        return time_slot

    def create(self, validated_data):
        customer = self.context["request"].user
        return book_time_slot(customer, validated_data["time_slot"])

    def get_cancelled_by(self, obj) -> str | None:
        if obj.cancelled_by_id is None:
            return None
        if obj.cancelled_by_id == obj.customer_id:
            return "customer"
        if obj.cancelled_by_id == obj.time_slot.service.business.owner_id:
            return "business"
        return "platform"  # e.g. staff, via the admin


class OwnBookingField(serializers.PrimaryKeyRelatedField):
    """A booking id that must belong to the logged-in customer.

    Someone else's booking gets the same "does not exist" error as an id that
    really does not exist, so nobody can discover which bookings exist.
    """

    def get_queryset(self):
        return Booking.objects.filter(customer=self.context["request"].user)


class ReviewSerializer(serializers.ModelSerializer):
    # Sent when creating a review, never shown: booking ids stay private
    booking = OwnBookingField(write_only=True)
    # Reviews are public: first name only, never the full name or contact (R6)
    reviewer = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = [
            "id",
            "booking",
            "reviewer",
            "rating",
            "comment",
            "created_at",
            "updated_at",
        ]

    def get_reviewer(self, obj) -> str:
        # first_name is optional at register. Never fall back to username or email
        return obj.booking.customer.first_name or "Anonymous"

    def validate_booking(self, booking):
        # self.instance is None when creating, and the review when editing
        if self.instance is not None:
            raise serializers.ValidationError("A review's booking cannot be changed.")
        return booking

    def create(self, validated_data):
        # Always through the service: it holds the rules and updates the average
        return create_review(
            self.context["request"].user,
            validated_data["booking"],
            validated_data["rating"],
            validated_data.get("comment", ""),
        )

    def update(self, instance, validated_data):
        return update_review(
            instance,
            rating=validated_data.get("rating"),
            comment=validated_data.get("comment"),
        )
