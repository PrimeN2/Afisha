from django.db.models import Exists, OuterRef
from django.db.models.functions import Now


def filter_events(queryset, values, offers_with_availability):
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
