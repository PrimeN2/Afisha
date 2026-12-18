from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import filters, mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from . import services
from .filters import StableOrderingFilter
from .customers import customer_profile
from .permissions import IsOrderOwner
from .queries import customer_orders, tickets_with_details
from .models import Order, OrderItem, OrderStatus, Payment, PaymentOutcome, Ticket


class TicketSerializer(serializers.ModelSerializer):
    order_id = serializers.IntegerField(source="order_item.order_id")
    event_title = serializers.CharField(source="order_item.offer.event.title")
    category = serializers.CharField(source="order_item.offer.category.name")
    price_at_purchase = serializers.DecimalField(
        source="order_item.unit_price", max_digits=10, decimal_places=2
    )

    class Meta:
        model = Ticket
        fields = ["id", "ticket_code", "order_id", "event_title", "category", "price_at_purchase", "issued_at"]


class OrderItemSerializer(serializers.ModelSerializer):
    offer_id = serializers.IntegerField()
    event_title = serializers.CharField(source="offer.event.title")
    category = serializers.CharField(source="offer.category.name")

    class Meta:
        model = OrderItem
        fields = ["id", "offer_id", "event_title", "category", "quantity", "unit_price"]


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = ["id", "order", "outcome", "amount", "created_at"]


class PaySerializer(serializers.Serializer):
    outcome = serializers.ChoiceField(choices=PaymentOutcome.choices)


class KeySerializer(serializers.Serializer):
    idempotency_key = serializers.RegexField(r"\A[A-Za-z0-9._-]{1,64}\Z", trim_whitespace=False)


def parse_payment_key(headers):
    serializer = KeySerializer(data={"idempotency_key": headers.get("Idempotency-Key")})
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data["idempotency_key"]


class PayResultSerializer(serializers.Serializer):
    payment = PaymentSerializer()
    tickets = TicketSerializer(many=True)


class OrderSerializer(serializers.ModelSerializer):
    status = serializers.ChoiceField(source="effective_status", choices=OrderStatus.choices)
    items = OrderItemSerializer(many=True)
    total = serializers.DecimalField(max_digits=14, decimal_places=2)
    payments = PaymentSerializer(many=True)

    class Meta:
        model = Order
        fields = [
            "id", "reference", "status", "created_at", "expires_at", "paid_at", "items", "total",
            "payments",
        ]


class NewItemSerializer(serializers.Serializer):
    offer_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    quantity = serializers.IntegerField(min_value=1, max_value=20)


class ReserveSerializer(serializers.Serializer):
    items = NewItemSerializer(many=True, allow_empty=False, max_length=10)


class OrderFilters(serializers.Serializer):
    status = serializers.ChoiceField(choices=OrderStatus.choices, required=False)


@extend_schema_view(
    list=extend_schema(parameters=[OrderFilters]),
    create=extend_schema(request=ReserveSerializer, responses={201: OrderSerializer}),
)
class OrderViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated, IsOrderOwner]
    filter_backends = [StableOrderingFilter]
    ordering_fields = ["id", "created_at", "paid_at", "total"]
    ordering = ["-created_at", "-id"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Order.objects.none()
        queryset = customer_orders(customer_profile(self.request.user))
        if self.action == "list":
            params = OrderFilters(data=self.request.query_params)
            params.is_valid(raise_exception=True)
            if "status" in params.validated_data:
                queryset = queryset.filter(effective_status=params.validated_data["status"])
        return queryset

    def serialized_order(self, order_id):
        return self.get_serializer(self.get_queryset().get(pk=order_id)).data

    def create(self, request):
        serializer = ReserveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        customer = customer_profile(request.user)
        order_id = services.reserve(customer.pk, serializer.validated_data["items"])
        return Response(self.serialized_order(order_id), status=status.HTTP_201_CREATED)

    @extend_schema(
        request=PaySerializer,
        responses={200: PayResultSerializer},
        parameters=[
            OpenApiParameter(
                "Idempotency-Key", str, OpenApiParameter.HEADER, required=True,
                description="Ключ из 1–64 символов A–Z, a–z, 0–9, точки, дефиса и подчёркивания.",
            ),
        ],
    )
    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        order = self.get_object()
        serializer = PaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key = parse_payment_key(request.headers)
        result = services.payment_result(
            order.customer_id, order.pk, key,
            serializer.validated_data["outcome"],
        )
        return Response(PayResultSerializer(result).data)

    @extend_schema(request=None, responses={200: OrderSerializer})
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        order = self.get_object()
        services.cancel(order.customer_id, order.pk)
        return Response(self.serialized_order(order.pk))


class TicketViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = TicketSerializer
    filter_backends = [filters.SearchFilter, StableOrderingFilter]
    search_fields = ["ticket_code", "order_item__offer__event__title"]
    ordering_fields = ["issued_at", "id"]
    ordering = ["-issued_at", "-id"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Ticket.objects.none()
        return tickets_with_details().filter(
            order_item__order__customer=customer_profile(self.request.user)
        )
