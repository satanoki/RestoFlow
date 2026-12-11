from django.db.models import Prefetch

from .models import (
    DiningTable,
    IdempotentCommand,
    KitchenBatch,
    LineModifier,
    MenuCategory,
    MenuItem,
    OrderGuest,
    OrderLine,
    SalesOrder,
)


def catalog():
    items = MenuItem.objects.order_by("name").prefetch_related("variants__modifier_groups__options")
    return MenuCategory.objects.order_by("sort_order", "name").prefetch_related(Prefetch("items", queryset=items))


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
