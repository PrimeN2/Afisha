from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import generics, serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.validators import UniqueValidator

from .models import Customer
from .permissions import IsCustomerSelf


User = get_user_model()


def normalize_email_field(data):
    if isinstance(data, dict) and isinstance(data.get("email"), str):
        return {**data, "email": data["email"].strip().lower()}
    return data


def validate_registration_password(password, username, email):
    try:
        password_validation.validate_password(password, User(username=username, email=email))
    except DjangoValidationError as exc:
        raise serializers.ValidationError({"password": exc.messages}) from exc


class CustomerSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = Customer
        fields = ["id", "username", "email", "first_name", "last_name", "registered_at"]
        read_only_fields = ["registered_at"]

    def to_internal_value(self, data):
        return super().to_internal_value(normalize_email_field(data))

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save(update_fields=validated_data.keys())
        return instance


class RegisterSerializer(CustomerSerializer):
    username = serializers.CharField(
        max_length=150,
        validators=[*User._meta.get_field("username").validators,
                    UniqueValidator(queryset=User.objects.all())],
    )
    password = serializers.CharField(max_length=128, trim_whitespace=False, write_only=True)

    class Meta(CustomerSerializer.Meta):
        fields = [*CustomerSerializer.Meta.fields, "password"]

    def validate(self, attrs):
        validate_registration_password(attrs["password"], attrs["username"], attrs["email"])
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        user = User.objects.create_user(
            username=validated_data.pop("username"), password=validated_data.pop("password")
        )
        return Customer.objects.create(user=user, **validated_data)

    def to_representation(self, instance):
        return CustomerSerializer(instance, context=self.context).data


def customer_profile(user):
    try:
        return user.customer_profile
    except Customer.DoesNotExist as exc:
        raise NotFound("Профиль покупателя не найден.") from exc


class RegisterView(generics.CreateAPIView):
    serializer_class = RegisterSerializer
    authentication_classes = []
    permission_classes = [AllowAny]


class ProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = CustomerSerializer
    permission_classes = [IsAuthenticated, IsCustomerSelf]
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        customer = customer_profile(self.request.user)
        self.check_object_permissions(self.request, customer)
        return customer
