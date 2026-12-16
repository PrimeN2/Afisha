from decimal import Decimal

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .constants import IMMUTABLE_OFFER_RELATIONS
from .models import Offer


class OfferSerializer(serializers.ModelSerializer):
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    capacity = serializers.IntegerField(min_value=1, max_value=2_147_483_647)
    available = serializers.SerializerMethodField()
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = Offer
        fields = ["id", "event", "category", "category_name", "price", "capacity", "available"]

    def validate(self, attrs):
        if self.instance and any(
            field in attrs and attrs[field].pk != getattr(self.instance, f"{field}_id")
            for field in ("event", "category")
        ):
            raise serializers.ValidationError("Мероприятие и категорию предложения менять нельзя.")
        return attrs

    def update(self, instance, validated_data):
        updated = super().update(instance, validated_data)
        if hasattr(updated, "available"):
            del updated.available
        return updated

    @extend_schema_field(serializers.IntegerField)
    def get_available(self, instance):
        instance.available = instance.available_seats
        return instance.available
