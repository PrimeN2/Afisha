from decimal import Decimal
from pathlib import Path

from django.db import connection
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView


from .constants import INVALID_DATE_RANGE

SQL_DIR = Path(__file__).resolve().with_name("sql") / "reports"
REPORTS = {
    "availability": ("Доступность билетов по предложениям", {"event_id"}),
    "orders": ("Заказы с объёмом и суммой", {"customer_id"}),
    "revenue": ("Выручка мероприятий", {"event_id", "min_revenue", "paid_from", "paid_before"}),
    "events-without-sales": ("Опубликованные мероприятия без покупок", set()),
    "vip-buyers": ("Покупатели с оплаченными билетами VIP", set()),
    "occupancy": ("Квота, брони, продажи и рейтинг на площадке", {"event_id"}),
    "sales-trends": ("Помесячная динамика и накопленная выручка", {"paid_from", "paid_before"}),
    "monthly-sales": ("Снимок помесячных продаж по категориям", set()),
}


DEFAULT_REPORT_LIMIT = 20
MAX_REPORT_LIMIT = 100
MAX_REPORT_OFFSET = 2**31 - 1
PAGINATION_KEYS = {"limit", "offset"}


class ReportFilters(serializers.Serializer):
    event_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    customer_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    min_revenue = serializers.DecimalField(max_digits=16, decimal_places=2, min_value=Decimal(0), required=False)
    paid_from = serializers.DateTimeField(required=False)
    paid_before = serializers.DateTimeField(required=False)
    limit = serializers.IntegerField(min_value=1, max_value=MAX_REPORT_LIMIT, default=DEFAULT_REPORT_LIMIT)
    offset = serializers.IntegerField(min_value=0, max_value=MAX_REPORT_OFFSET, default=0)

    def validate(self, attrs):
        start, end = attrs.get("paid_from"), attrs.get("paid_before")
        if start and end and start >= end:
            raise serializers.ValidationError(INVALID_DATE_RANGE)
        return attrs


class ReportResultSerializer(serializers.Serializer):
    results = serializers.ListField(child=serializers.DictField())
    next_offset = serializers.IntegerField(allow_null=True)


class ReportDescriptionSerializer(serializers.Serializer):
    name = serializers.CharField()
    description = serializers.CharField()
    filters = serializers.ListField(child=serializers.CharField())


def run_report(name, *, limit=DEFAULT_REPORT_LIMIT, offset=0, **params):
    query = (SQL_DIR / f"{name}.sql").read_text(encoding="utf-8").strip()
    bound_params = {
        "event_id": None, "customer_id": None, "min_revenue": Decimal(0),
        "paid_from": None, "paid_before": None, **params, "limit": limit + 1, "offset": offset,
    }
    with connection.cursor() as cursor:
        cursor.execute(query + " LIMIT %(limit)s OFFSET %(offset)s", bound_params)
        columns = [column.name for column in cursor.description]
        rows = cursor.fetchall()
    return {
        "results": [
            {key: str(value) if isinstance(value, Decimal) else value
             for key, value in zip(columns, row, strict=True)}
            for row in rows[:limit]
        ],
        "next_offset": offset + limit if len(rows) > limit else None,
    }


def validated_report_params(name, query_params):
    if name not in REPORTS:
        raise NotFound("Отчёт не найден.")
    params = ReportFilters(data=query_params)
    params.is_valid(raise_exception=True)
    unsupported = set(query_params) - REPORTS[name][1] - PAGINATION_KEYS
    if unsupported:
        raise serializers.ValidationError({"filters": sorted(unsupported)})
    return params.validated_data


class ReportListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(responses=ReportDescriptionSerializer(many=True))
    def get(self, request):
        return Response([
            {"name": name, "description": description, "filters": sorted(filters)}
            for name, (description, filters) in REPORTS.items()
        ])


class ReportDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        parameters=[
            OpenApiParameter("name", str, OpenApiParameter.PATH, enum=list(REPORTS)),
            ReportFilters,
        ],
        responses=ReportResultSerializer,
        description="Список отчётов и допустимые фильтры доступны через GET /api/reports/.",
    )
    def get(self, request, name):
        return Response(run_report(name, **validated_report_params(name, request.query_params)))
