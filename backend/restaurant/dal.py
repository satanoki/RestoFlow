from hashlib import sha256

from django.db import connection
from django.db.models import Max, Prefetch

from .models import (
    DiningTable,
    Employee,
    IdempotentCommand,
    KitchenBatch,
    LineModifier,
    MenuCategory,
    MenuItem,
    MenuVariant,
    OrderGuest,
    OrderLine,
    SalesOrder,
)


def catalog():
    from .models import ItemModifier, ItemModifierGroup

    groups = ItemModifierGroup.objects.filter(archived_at__isnull=True).prefetch_related(
        Prefetch("options", queryset=ItemModifier.objects.filter(archived_at__isnull=True).order_by("id"))
    ).order_by("id")
    variants = MenuVariant.objects.filter(archived_at__isnull=True).prefetch_related(
        Prefetch("modifier_groups", queryset=groups)
    ).order_by("id")
    items = MenuItem.objects.filter(archived_at__isnull=True).prefetch_related(
        Prefetch("variants", queryset=variants)
    ).order_by("name")
    return MenuCategory.objects.filter(archived_at__isnull=True).prefetch_related(
        Prefetch("items", queryset=items)
    ).order_by("sort_order", "name")


def get_guest(order_id, guest_no):
    return OrderGuest.objects.get(order_id=order_id, guest_no=guest_no)


def get_line(order_id, line_no):
    return OrderLine.objects.get(order_id=order_id, line_no=line_no)


def get_batch(order_id, batch_no):
    return KitchenBatch.objects.get(order_id=order_id, batch_no=batch_no)


def line_modifiers(order_id, line_no):
    return LineModifier.objects.filter(order_id=order_id, line_no=line_no).order_by("modifier_id")


def get_receipt(actor_id, operation, request_key):
    return IdempotentCommand.objects.get(actor_id=actor_id, operation=operation, request_key=request_key)


# Call inside the service transaction, in order: order, tables, then menu items.
def lock_order(order_id):
    return SalesOrder.objects.select_for_update().get(id=order_id)


def lock_tables(table_ids):
    return list(DiningTable.objects.filter(id__in=table_ids).order_by("id").select_for_update())


def lock_menu_items(item_ids):
    return list(MenuItem.objects.filter(id__in=item_ids).order_by("id").select_for_update())


def consume_pin_attempt(key, limit):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO pin_attempt_bucket (key, attempts, expires_at)
            VALUES (%s, 1, statement_timestamp() + interval '60 seconds')
            ON CONFLICT (key) DO UPDATE SET
                attempts = CASE WHEN pin_attempt_bucket.expires_at <= statement_timestamp() THEN 1
                                ELSE least(pin_attempt_bucket.attempts + 1, %s + 1) END,
                expires_at = CASE WHEN pin_attempt_bucket.expires_at <= statement_timestamp()
                                  THEN EXCLUDED.expires_at ELSE pin_attempt_bucket.expires_at END
            RETURNING CASE WHEN attempts > %s
                           THEN greatest(1, ceil(extract(epoch FROM expires_at - statement_timestamp())))::integer
                           ELSE 0 END
            """,
            (key, limit, limit),
        )
        return cursor.fetchone()[0]


def lock_command(actor_id, operation, request_key):
    identity = f"{actor_id}:{operation}:{request_key}".encode()
    lock_id = int.from_bytes(sha256(identity).digest()[:8], signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_id])


def order_lines(order_id):
    return OrderLine.objects.filter(order_id=order_id).order_by("line_no")


def draft_lines(order_id):
    return order_lines(order_id).filter(state=OrderLine.State.DRAFT)


def order_modifiers(order_ids):
    return LineModifier.objects.filter(order_id__in=order_ids).order_by("modifier_id")


def next_line_no(order_id):
    return (order_lines(order_id).aggregate(number=Max("line_no"))["number"] or 0) + 1


def next_guest_no(order_id):
    return (OrderGuest.objects.filter(order_id=order_id).aggregate(number=Max("guest_no"))["number"] or 0) + 1


def next_batch_no(order_id):
    return (KitchenBatch.objects.filter(order_id=order_id).aggregate(number=Max("batch_no"))["number"] or 0) + 1


def get_variant(variant_id):
    return MenuVariant.objects.select_related("item__category").prefetch_related("modifier_groups__options").get(
        pk=variant_id
    )


def lock_employee_changes():
    # Separate two-integer advisory namespace from the bigint command keys.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(1, 1)")


def lock_employee(employee_id):
    return Employee.objects.select_for_update(no_key=True).filter(pk=employee_id).first()
