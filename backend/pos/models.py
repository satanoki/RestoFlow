from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q


class Employee(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Администратор"
        WAITER = "waiter", "Официант"
        COOK = "cook", "Повар"

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.WAITER)


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ["name"]


class Dish(models.Model):
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="dishes")
    name = models.CharField(max_length=120, unique=True)
    price = models.PositiveIntegerField()
    available = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.CheckConstraint(condition=Q(price__gt=0), name="dish_price_positive")]


class Table(models.Model):
    number = models.PositiveIntegerField(unique=True)
    seats = models.PositiveSmallIntegerField(default=4)

    class Meta:
        ordering = ["number"]


class Order(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "Новый"
        ACCEPTED = "accepted", "Принят"
        COOKING = "cooking", "Готовится"
        READY = "ready", "Готов"
        SERVED = "served", "Выдан"
        COMPLETED = "completed", "Завершён"
        CANCELLED = "cancelled", "Отменён"

    class Payment(models.TextChoices):
        CASH = "cash", "Наличными"
        CARD = "card", "Безналично"

    table = models.ForeignKey(Table, null=True, blank=True, on_delete=models.PROTECT)
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NEW, db_index=True)
    comment = models.CharField(max_length=500, blank=True)
    total = models.PositiveBigIntegerField(default=0)
    version = models.PositiveIntegerField(default=1)
    request_id = models.UUIDField(unique=True, null=True, editable=False)
    payment = models.CharField(max_length=5, choices=Payment.choices, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["table"], condition=Q(table__isnull=False) &
                                    ~Q(status__in=["completed", "cancelled"]), name="one_active_order_per_table"),
            models.CheckConstraint(
                condition=~Q(status="completed") | (Q(paid_at__isnull=False, completed_at__isnull=False) & ~Q(payment="")),
                name="completed_order_is_paid",
            ),
        ]


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    dish = models.ForeignKey(Dish, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    price = models.PositiveIntegerField()
    quantity = models.PositiveSmallIntegerField()
    comment = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="item_quantity_positive")]


class OrderEvent(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="events")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT)
    action = models.CharField(max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)
