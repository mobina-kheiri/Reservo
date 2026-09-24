from rest_framework import serializers

from businesses.models import BusinessProfile, Category


class BusinessProfileSerializer(serializers.ModelSerializer):
    category = serializers.SlugRelatedField(
        slug_field="slug",
        queryset=Category.objects.filter(is_active=True),
    )

    class Meta:
        model = BusinessProfile
        fields = ["id", "name", "description", "city", "category", "average_rating"]
