from rest_framework import serializers

from businesses.models import BusinessProfile, Category, Service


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
