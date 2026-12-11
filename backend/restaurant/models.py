from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Cast
from django.db.models.lookups import Exact
from django.utils import timezone


class Employee(AbstractBaseUser):
    class Role(models.TextChoices):
        WAITER = "WAITER"
        COOK = "COOK"
        ADMIN = "ADMIN"

    username = models.CharField(max_length=150, unique=True)
    display_name = models.CharField(max_length=150)
    pin_lookup = models.CharField(max_length=64, unique=True)
    role = models.CharField(max_length=16, choices=Role.choices)
    is_active = models.BooleanField(default=True)
    auth_version = models.BigIntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(default=timezone.now)

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["display_name", "role"]
    objects = BaseUserManager()

    class Meta:
        db_table = "employee"
        constraints = [
            models.CheckConstraint(condition=Q(role__in=["WAITER", "COOK", "ADMIN"]), name="employee_role"),
            models.CheckConstraint(condition=Q(auth_version__gt=0), name="employee_auth_version_positive"),
            models.CheckConstraint(condition=Q(pin_lookup__regex=r"^[0-9a-f]{64}$"), name="employee_pin_lookup_hex"),
        ]


class DiningTable(models.Model):
    label = models.CharField(max_length=50, unique=True)
    grid_col = models.SmallIntegerField()
    grid_row = models.SmallIntegerField()
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "dining_table"
        constraints = [
            models.UniqueConstraint(fields=["grid_col", "grid_row"], name="dining_table_grid_cell_unique"),
            models.CheckConstraint(
                condition=Q(grid_col__range=(0, 2), grid_row__range=(0, 6)), name="dining_table_grid_bounds",
            ),
        ]


class MenuCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    sort_order = models.IntegerField()
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "menu_category"
        constraints = [
            models.CheckConstraint(condition=Q(sort_order__gte=0), name="menu_category_sort_nonnegative"),
        ]


class MenuItem(models.Model):
    category = models.ForeignKey(MenuCategory, on_delete=models.PROTECT, related_name="items")
    name = models.CharField(max_length=160)
    is_available = models.BooleanField()
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "menu_item"
        constraints = [
            models.UniqueConstraint(fields=["category", "name"], name="menu_item_category_name_unique"),
        ]


class MenuVariant(models.Model):
    item = models.ForeignKey(MenuItem, on_delete=models.PROTECT, related_name="variants")
    name = models.CharField(max_length=100)
    price_minor = models.BigIntegerField()
    is_available = models.BooleanField()
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "menu_variant"
        constraints = [
            models.UniqueConstraint(fields=["item", "name"], name="menu_variant_item_name_unique"),
            models.CheckConstraint(condition=Q(price_minor__gte=0), name="menu_variant_price_nonnegative"),
        ]


class ItemModifierGroup(models.Model):
    variant = models.ForeignKey(MenuVariant, on_delete=models.PROTECT, related_name="modifier_groups")
    name = models.CharField(max_length=100)
    min_choices = models.SmallIntegerField()
    max_choices = models.SmallIntegerField()
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "item_modifier_group"
        constraints = [
            models.UniqueConstraint(fields=["variant", "name"], name="modifier_group_variant_name_unique"),
            models.CheckConstraint(
                condition=Q(min_choices__gte=0, max_choices__gte=F("min_choices")), name="modifier_group_choice_range",
            ),
        ]


class ItemModifier(models.Model):
    group = models.ForeignKey(ItemModifierGroup, on_delete=models.PROTECT, related_name="options")
    name = models.CharField(max_length=100)
    extra_minor = models.BigIntegerField()
    max_quantity = models.SmallIntegerField(default=1, db_default=1)
    is_available = models.BooleanField()
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "item_modifier"
        constraints = [
            models.UniqueConstraint(fields=["group", "name"], name="modifier_group_name_unique"),
            models.CheckConstraint(
                condition=Q(extra_minor__gte=0, max_quantity__gt=0), name="modifier_price_quantity_range",
            ),
        ]


class SalesOrder(models.Model):
    class Channel(models.TextChoices):
        DINE_IN = "DINE_IN"
        TAKEAWAY = "TAKEAWAY"

    class State(models.TextChoices):
        OPEN = "OPEN"
        CLOSED = "CLOSED"
        CANCELLED = "CANCELLED"

    channel = models.CharField(max_length=12, choices=Channel.choices)
    table = models.ForeignKey(DiningTable, on_delete=models.PROTECT, null=True, blank=True)
    responsible = models.ForeignKey(Employee, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    responsible_name = models.CharField(max_length=150, null=True, blank=True)
    created_by = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=12, choices=State.choices)
    discount_bp = models.IntegerField(default=0, db_default=0)
    version = models.BigIntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(default=timezone.now)
    bill_requested_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_total_minor = models.BigIntegerField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "sales_order"
        constraints = [
            models.CheckConstraint(
                condition=Q(channel="DINE_IN", table__isnull=False, responsible__isnull=False,
                            responsible_name__isnull=False) & ~Q(responsible_name="")
                | Q(channel="TAKEAWAY", table__isnull=True, responsible__isnull=True, responsible_name__isnull=True),
                name="sales_order_channel_fields",
            ),
            models.CheckConstraint(
                condition=Q(discount_bp__range=(0, 10000), version__gt=0), name="sales_order_discount_version_range",
            ),
            models.CheckConstraint(
                condition=Q(state="OPEN", closed_at__isnull=True, closed_total_minor__isnull=True,
                            cancelled_at__isnull=True)
                | Q(state="CLOSED", closed_at__isnull=False, closed_total_minor__isnull=False,
                    closed_total_minor__gte=0, cancelled_at__isnull=True)
                | Q(state="CANCELLED", closed_at__isnull=True, closed_total_minor__isnull=True,
                    cancelled_at__isnull=False, bill_requested_at__isnull=True),
                name="sales_order_state_fields",
            ),
            models.UniqueConstraint(
                fields=["table"], condition=Q(state="OPEN", table__isnull=False), name="sales_order_one_open_per_table",
            ),
        ]
        indexes = [
            models.Index(fields=["state", "closed_at", "id"], name="sales_order_history_idx"),
            models.Index(fields=["responsible", "state", "created_at"], name="sales_order_responsible_idx"),
            models.Index(fields=["cancelled_at"], name="sales_order_cancelled_idx"),
        ]


class OrderGuest(models.Model):
    pk = models.CompositePrimaryKey("order_id", "guest_no")
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, db_index=False)
    guest_no = models.IntegerField()
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "order_guest"
        constraints = [models.CheckConstraint(condition=Q(guest_no__gt=0), name="order_guest_number_positive")]


class KitchenBatch(models.Model):
    pk = models.CompositePrimaryKey("order_id", "batch_no")
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, db_index=False)
    batch_no = models.IntegerField()
    sent_by = models.ForeignKey(Employee, on_delete=models.PROTECT)
    sent_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "kitchen_batch"
        constraints = [models.CheckConstraint(condition=Q(batch_no__gt=0), name="kitchen_batch_number_positive")]
        indexes = [models.Index(fields=["sent_at", "order", "batch_no"], name="kitchen_batch_queue_idx")]


class OrderLine(models.Model):
    class State(models.TextChoices):
        DRAFT = "DRAFT"
        QUEUED = "QUEUED"
        READY = "READY"
        SERVED = "SERVED"
        CANCELLED = "CANCELLED"

    pk = models.CompositePrimaryKey("order_id", "line_no")
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, db_index=False)
    line_no = models.IntegerField()
    # PostgreSQL ties local numbers to this order via composite FKs in 0002.
    guest_no = models.IntegerField(null=True, blank=True)
    variant = models.ForeignKey(MenuVariant, on_delete=models.PROTECT, db_index=False)
    item_name = models.CharField(max_length=160)
    variant_name = models.CharField(max_length=100)
    base_price_minor = models.BigIntegerField()
    quantity = models.IntegerField()
    course_no = models.SmallIntegerField(default=0, db_default=0)
    comment = models.CharField(max_length=500, default="", db_default="", blank=True)
    batch_no = models.IntegerField(null=True, blank=True)
    state = models.CharField(max_length=12, choices=State.choices)
    course_released_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    served_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "order_line"
        constraints = [
            models.CheckConstraint(
                condition=Q(line_no__gt=0, base_price_minor__gte=0, quantity__gt=0, course_no__range=(0, 3)),
                name="order_line_number_price_range",
            ),
            models.CheckConstraint(
                condition=Q(state="DRAFT", batch_no__isnull=True, course_released_at__isnull=True,
                            ready_at__isnull=True, served_at__isnull=True, cancelled_at__isnull=True)
                | Q(state="QUEUED", batch_no__isnull=False, ready_at__isnull=True, served_at__isnull=True,
                    cancelled_at__isnull=True)
                | Q(state="READY", batch_no__isnull=False, course_released_at__isnull=False,
                    ready_at__isnull=False, served_at__isnull=True, cancelled_at__isnull=True)
                | Q(state="SERVED", batch_no__isnull=False, course_released_at__isnull=False,
                    ready_at__isnull=False, served_at__isnull=False, cancelled_at__isnull=True)
                | Q(state="CANCELLED", cancelled_at__isnull=False),
                name="order_line_state_fields",
            ),
            models.CheckConstraint(
                condition=(
                    Q(batch_no__isnull=False) | Q(course_released_at__isnull=True, ready_at__isnull=True,
                                                 served_at__isnull=True)
                ) & (Q(batch_no__isnull=True) | Q(course_no__gt=0) | Q(course_released_at__isnull=False))
                & (Q(ready_at__isnull=True) | Q(course_released_at__isnull=False, ready_at__gte=F("course_released_at")))
                & (Q(served_at__isnull=True) | Q(ready_at__isnull=False, served_at__gte=F("ready_at")))
                & (Q(cancelled_at__isnull=True) | (
                    (Q(course_released_at__isnull=True) | Q(cancelled_at__gte=F("course_released_at")))
                    & (Q(ready_at__isnull=True) | Q(cancelled_at__gte=F("ready_at")))
                    & (Q(served_at__isnull=True) | Q(cancelled_at__gte=F("served_at")))
                )),
                name="order_line_timestamp_sequence",
            ),
        ]
        indexes = [
            models.Index(fields=["order", "batch_no", "state"], condition=Q(batch_no__isnull=False),
                         name="order_line_queue_idx"),
            models.Index(fields=["order", "guest_no"], name="order_line_guest_idx"),
            models.Index(fields=["order", "state", "variant"], name="order_line_sales_idx"),
            models.Index(fields=["variant", "order"], name="order_line_variant_order_idx"),
            models.Index(fields=["cancelled_at"], condition=Q(state="CANCELLED", batch_no__isnull=False),
                         name="order_line_cancelled_idx"),
        ]


class LineModifier(models.Model):
    pk = models.CompositePrimaryKey("order_id", "line_no", "modifier_id")
    order_id = models.BigIntegerField()
    line_no = models.IntegerField()
    modifier = models.ForeignKey(ItemModifier, on_delete=models.PROTECT)
    group_name = models.CharField(max_length=100)
    modifier_name = models.CharField(max_length=100)
    extra_minor = models.BigIntegerField()
    quantity = models.SmallIntegerField()

    class Meta:
        db_table = "line_modifier"
        constraints = [
            models.CheckConstraint(condition=Q(extra_minor__gte=0, quantity__gt=0), name="line_modifier_price_quantity"),
        ]


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "CASH"
        CASHLESS = "CASHLESS"
        MIXED = "MIXED"

    order = models.OneToOneField(SalesOrder, primary_key=True, on_delete=models.PROTECT)
    amount_minor = models.BigIntegerField()
    method = models.CharField(max_length=8, choices=Method.choices)
    cash_minor = models.BigIntegerField()
    card_minor = models.BigIntegerField()
    cash_received_minor = models.BigIntegerField()
    received_by = models.ForeignKey(Employee, on_delete=models.PROTECT)
    paid_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "payment"
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_minor__gt=0, cash_minor__gte=0, card_minor__gte=0)
                & Q(cash_received_minor__gte=F("cash_minor"))
                & (Q(cash_minor__gt=0) | Q(cash_received_minor=0))
                & Exact(Cast("cash_minor", models.DecimalField(max_digits=20, decimal_places=0)) + F("card_minor"),
                        F("amount_minor")),
                name="payment_amounts_valid",
            ),
            models.CheckConstraint(
                condition=Q(method="CASH", cash_minor__gt=0, card_minor=0)
                | Q(method="CASHLESS", cash_minor=0, card_minor__gt=0)
                | Q(method="MIXED", cash_minor__gt=0, card_minor__gt=0),
                name="payment_method_parts",
            ),
        ]


class AuditEvent(models.Model):
    actor = models.ForeignKey(Employee, on_delete=models.PROTECT, db_index=False)
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, null=True, blank=True, db_index=False)
    action = models.CharField(max_length=48)
    subject_type = models.CharField(max_length=48)
    subject_ref = models.CharField(max_length=100)
    occurred_at = models.DateTimeField(default=timezone.now)
    reason = models.CharField(max_length=500, null=True, blank=True)
    before_state = models.JSONField(null=True, blank=True)
    after_state = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "audit_event"
        indexes = [
            models.Index(fields=["order", "occurred_at"], name="audit_event_order_time_idx"),
            models.Index(fields=["actor", "occurred_at"], name="audit_event_actor_time_idx"),
        ]


class IdempotentCommand(models.Model):
    pk = models.CompositePrimaryKey("actor_id", "operation", "request_key")
    actor = models.ForeignKey(Employee, on_delete=models.PROTECT, db_index=False)
    operation = models.CharField(max_length=48)
    request_key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, null=True, blank=True)
    status_code = models.SmallIntegerField()
    receipt = models.JSONField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "idempotent_command"
        constraints = [
            models.CheckConstraint(condition=Q(status_code__gte=200, status_code__lt=300), name="command_success_status"),
            models.CheckConstraint(condition=Q(request_hash__regex=r"^[0-9a-f]{64}$"), name="command_request_hash_hex"),
        ]


class PinAttemptBucket(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    attempts = models.PositiveIntegerField()
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        db_table = "pin_attempt_bucket"
