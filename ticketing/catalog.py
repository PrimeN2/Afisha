from decimal import Decimal

from django.db import connection, transaction
from django.db.models import BigIntegerField, Exists, F, Func, OuterRef, Prefetch
from django.db.models.functions import Now
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import filters, serializers, status, viewsets
from rest_framework.permissions import BasePermission, SAFE_METHODS
from rest_framework.response import Response

from .models import Event, Offer, TicketCategory, Venue


class PublicReadStaffWrite(BasePermission):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or request.user.is_staff


class StableOrderingFilter(filters.OrderingFilter):
    def get_ordering(self, request, queryset, view):
        ordering = tuple(super().get_ordering(request, queryset, view) or ())
        if not any(field.lstrip("-") == "id" for field in ordering):
            return (*ordering, "id")
        return ordering


class VenueSerializer(serializers.ModelSerializer):
    class Meta:
        model = Venue
        fields = ["id", "name", "city", "address"]


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = TicketCategory
        fields = ["id", "name", "description"]


class OfferSerializer(serializers.ModelSerializer):
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    capacity = serializers.IntegerField(min_value=1, max_value=2_147_483_647)
    available = serializers.IntegerField(read_only=True)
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

    def to_representation(self, instance):
        if not hasattr(instance, "available"):
            # A newly written offer has not been loaded through the annotated queryset.
            with connection.cursor() as cursor:
                cursor.execute("SELECT available_tickets(%s)", [instance.pk])
                instance.available = cursor.fetchone()[0]
        return super().to_representation(instance)


class EventSerializer(serializers.ModelSerializer):
    venue_name = serializers.CharField(source="venue.name", read_only=True)
    city = serializers.CharField(source="venue.city", read_only=True)
    is_published = serializers.BooleanField(required=False)
    offers = OfferSerializer(many=True, read_only=True)

    class Meta:
        model = Event
        fields = [
            "id", "venue", "venue_name", "city", "title", "description",
            "starts_at", "ends_at", "is_published", "offers",
        ]

    def validate(self, attrs):
        starts_at = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        ends_at = attrs.get("ends_at", getattr(self.instance, "ends_at", None))
        if starts_at and ends_at and ends_at <= starts_at:
            raise serializers.ValidationError({"ends_at": "Окончание должно быть позже начала."})
        return attrs


class NewOfferSerializer(serializers.Serializer):
    category = serializers.PrimaryKeyRelatedField(queryset=TicketCategory.objects.all())
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    capacity = serializers.IntegerField(min_value=1, max_value=2_147_483_647)


class NewEventSerializer(EventSerializer):
    offers = NewOfferSerializer(many=True, required=False, max_length=30)

    def validate_offers(self, offers):
        if len({offer["category"].pk for offer in offers}) != len(offers):
            raise serializers.ValidationError("Каждую категорию можно добавить один раз.")
        return offers

    @transaction.atomic
    def create(self, validated_data):
        offers = validated_data.pop("offers", [])
        event = Event.objects.create(**validated_data)
        Offer.objects.bulk_create([Offer(event=event, **offer) for offer in offers])
        return event


class EventFilters(serializers.Serializer):
    city = serializers.CharField(required=False, max_length=120)
    venue_id = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    starts_from = serializers.DateTimeField(required=False)
    starts_before = serializers.DateTimeField(required=False)
    category_id = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    has_available = serializers.BooleanField(required=False)

    def validate(self, attrs):
        start, end = attrs.get("starts_from"), attrs.get("starts_before")
        if start and end and start >= end:
            raise serializers.ValidationError("Верхняя граница должна быть позже нижней.")
        return attrs


def offers_with_availability():
    return Offer.objects.select_related("category").annotate(
        available=Func(F("id"), function="available_tickets", output_field=BigIntegerField())
    ).order_by("id")


class CatalogViewSet(viewsets.ModelViewSet):
    permission_classes = [PublicReadStaffWrite]
    filter_backends = [filters.SearchFilter, StableOrderingFilter]
    ordering = ["id"]
    ordering_fields = ["id"]


class VenueViewSet(CatalogViewSet):
    queryset = Venue.objects.all()
    serializer_class = VenueSerializer
    search_fields = ["name", "city"]
    ordering_fields = ["id", "city", "name"]


class CategoryViewSet(CatalogViewSet):
    queryset = TicketCategory.objects.all()
    serializer_class = CategorySerializer
    search_fields = ["name"]
    ordering_fields = ["id", "name"]


class OfferViewSet(CatalogViewSet):
    serializer_class = OfferSerializer
    search_fields = ["event__title", "category__name"]
    ordering_fields = ["id", "price", "capacity", "available"]

    def get_queryset(self):
        queryset = offers_with_availability()
        if not self.request.user.is_staff:
            queryset = queryset.filter(event__is_published=True)
        return queryset


@extend_schema_view(
    list=extend_schema(parameters=[EventFilters]),
    create=extend_schema(request=NewEventSerializer, responses={201: EventSerializer}),
)
class EventViewSet(CatalogViewSet):
    serializer_class = EventSerializer
    search_fields = ["title", "venue__name"]
    ordering_fields = ["id", "title", "starts_at"]
    ordering = ["starts_at", "id"]

    def get_queryset(self):
        queryset = Event.objects.select_related("venue").prefetch_related(
            Prefetch("offers", queryset=offers_with_availability())
        )
        if not self.request.user.is_staff:
            queryset = queryset.filter(is_published=True)
        if self.action != "list":
            return queryset

        params = EventFilters(data=self.request.query_params)
        params.is_valid(raise_exception=True)
        values = params.validated_data
        for key, lookup in {
            "city": "venue__city__iexact",
            "venue_id": "venue_id",
            "starts_from": "starts_at__gte",
            "starts_before": "starts_at__lt",
        }.items():
            if key in values:
                queryset = queryset.filter(**{lookup: values[key]})
        matching_offers = offers_with_availability().filter(event_id=OuterRef("pk"))
        if "category_id" in values:
            matching_offers = matching_offers.filter(category_id=values["category_id"])
        if values.get("has_available"):
            matching_offers = matching_offers.filter(available__gt=0)
            queryset = queryset.filter(starts_at__gt=Now())
        if "category_id" in values or values.get("has_available"):
            queryset = queryset.filter(Exists(matching_offers))
        return queryset

    def create(self, request, *args, **kwargs):
        serializer = NewEventSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        event = serializer.save()
        result = self.get_serializer(self.get_queryset().get(pk=event.pk))
        return Response(result.data, status=status.HTTP_201_CREATED)
