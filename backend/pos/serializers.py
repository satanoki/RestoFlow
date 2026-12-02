from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import Category, Dish, Employee, Order, OrderItem, Table


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name"]


class DishSerializer(serializers.ModelSerializer):
    price = serializers.IntegerField(min_value=1, max_value=100_000_000)

    class Meta:
        model = Dish
        fields = ["id", "category", "name", "price", "available"]


class TableSerializer(serializers.ModelSerializer):
    active_order = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Table
        fields = ["id", "number", "seats", "active_order"]


class EmployeeSerializer(serializers.ModelSerializer):
    role = serializers.ChoiceField(choices=Employee.Role.choices, required=True)
    password = serializers.CharField(write_only=True, required=False, trim_whitespace=False, max_length=128)

    class Meta:
        model = Employee
        fields = ["id", "username", "first_name", "last_name", "role", "is_active", "password"]

    def validate(self, attrs):
        password = attrs.get("password")
        if not self.instance and not password:
            raise serializers.ValidationError({"password": "Укажите пароль."})
        if password is not None:
            try:
                validate_password(password, self.instance)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"password": exc.messages}) from exc
        return attrs

    def create(self, validated_data):
        return Employee.objects.create_user(**validated_data)

    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)
        for key, value in validated_data.items():
            setattr(instance, key, value)
        if password is not None:
            instance.set_password(password)
        instance.save()
        return instance


class ItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["id", "dish", "name", "price", "quantity", "comment"]


class OrderSerializer(serializers.ModelSerializer):
    items = ItemSerializer(many=True)
    table_number = serializers.IntegerField(source="table.number", default=None)
    employee_name = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ["id", "table", "table_number", "employee_name", "status", "comment",
                  "total", "version", "payment", "paid_at", "completed_at", "created_at", "items"]

    def get_employee_name(self, order):
        return order.employee.get_full_name() or order.employee.username


class ItemInput(serializers.Serializer):
    dish = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1, max_value=99)
    comment = serializers.CharField(max_length=250, allow_blank=True, default="")


class OrderInput(serializers.Serializer):
    items = ItemInput(many=True, min_length=1, max_length=100)
    comment = serializers.CharField(max_length=500, allow_blank=True, default="")

    def validate_items(self, items):
        if len({item["dish"] for item in items}) != len(items):
            raise serializers.ValidationError("Каждое блюдо должно быть указано одной строкой.")
        return items


class CreateOrderInput(OrderInput):
    table = serializers.PrimaryKeyRelatedField(queryset=Table.objects.all(), allow_null=True, default=None)
    request_id = serializers.UUIDField()


class VersionInput(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)


class EditOrderInput(OrderInput, VersionInput):
    pass


class StatusInput(VersionInput):
    status = serializers.ChoiceField(choices=Order.Status.choices)


class PaymentInput(VersionInput):
    payment = serializers.ChoiceField(choices=Order.Payment.choices)


class DateRange(serializers.Serializer):
    start = serializers.DateField(required=False)
    end = serializers.DateField(required=False)

    def validate(self, attrs):
        if attrs.get("start") and attrs.get("end") and attrs["start"] > attrs["end"]:
            raise serializers.ValidationError("Дата начала позже даты окончания.")
        return attrs
