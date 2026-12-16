from collections import defaultdict
from datetime import timedelta

from django.db.models import Exists, OuterRef
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from . import dal
from .models import (
    DiningTable,
    Employee,
    KitchenBatch,
    OrderGuest,
    OrderLine,
    Payment,
    SalesOrder,
)

BIGINT_MAX = 2**63 - 1
MONEY_MAX = 2**53 - 1
INT_MAX = 2**31 - 1
MINUTE = timedelta(minutes=1)


def get_order(order_id, *, locked=False):
    try:
        return dal.lock_order(order_id) if locked else SalesOrder.objects.get(pk=order_id)
    except SalesOrder.DoesNotExist as error:
        raise NotFound("Заказ не найден.") from error


def require_order_channel(order, module):
    if order.channel == SalesOrder.Channel.TAKEAWAY and module == "Waiter":
        raise NotFound("Заказ не найден.")


def require_order_scope(order, employee, module):
    require_order_channel(order, module)
    if order.state != SalesOrder.State.OPEN and employee.role == Employee.Role.WAITER:
        owner_id = order.responsible_id if order.table_id else order.created_by_id
        if owner_id != employee.pk:
            raise NotFound("Заказ не найден.")


def checked_minor(value):
    if not 0 <= value <= MONEY_MAX:
        raise ValidationError({"total_minor": "Сумма вне допустимого диапазона."})
    return value


def group_modifiers(order_ids):
    grouped = defaultdict(list)
    for modifier in dal.order_modifiers(order_ids):
        grouped[modifier.order_id, modifier.line_no].append(modifier)
    return grouped


def line_total(line, mods):
    unit = line.base_price_minor + sum(mod.quantity * mod.extra_minor for mod in mods)
    return checked_minor(line.quantity * unit)


def totals(lines, modifiers, discount_bp):
    subtotal = checked_minor(sum(
        line_total(line, modifiers[line.order_id, line.line_no])
        for line in lines if line.state != OrderLine.State.CANCELLED
    ))
    return subtotal, (subtotal * (10000 - discount_bp) + 5000) // 10000


def line_data(line, mods, sent_at=None, *, financial=False, now=None):
    timer_end = line.served_at or line.cancelled_at or now
    result = {
        "line_no": line.line_no, "guest_no": line.guest_no, "item_name": line.item_name,
        "variant_name": line.variant_name, "quantity": line.quantity, "state": line.state,
        "batch_no": line.batch_no, "course_no": line.course_no, "comment": line.comment,
        "course_released_at": line.course_released_at, "sent_at": sent_at,
        "timer_minutes": max(0, (timer_end - sent_at) // MINUTE) if timer_end and sent_at else None,
        "modifiers": [
            {"modifier_id": mod.modifier_id, "group_name": mod.group_name,
             "modifier_name": mod.modifier_name, "quantity": mod.quantity} for mod in mods
        ],
    }
    if financial:
        for data, mod in zip(result["modifiers"], mods):
            data["extra_minor"] = mod.extra_minor
        result.update(variant_id=line.variant_id, base_price_minor=line.base_price_minor,
                      line_total_minor=line_total(line, mods))
    return result


def order_details(order):
    lines = list(dal.order_lines(order.pk))
    modifiers = group_modifiers([order.pk])
    batches = dict(KitchenBatch.objects.filter(order=order).values_list("batch_no", "sent_at"))
    now = timezone.now()
    guests = list(OrderGuest.objects.filter(order=order, removed_at__isnull=True)
                  .order_by("guest_no").values_list("guest_no", flat=True))
    line_details = [line_data(line, modifiers[order.pk, line.line_no], batches.get(line.batch_no),
                              financial=True, now=now) for line in lines]
    subtotals = dict.fromkeys([*guests, None], 0)
    for line in line_details:
        if line["state"] != OrderLine.State.CANCELLED:
            subtotals[line["guest_no"]] += line["line_total_minor"]
    subtotal, total = totals(lines, modifiers, order.discount_bp)
    return {
        "id": order.pk, "channel": order.channel, "table_id": order.table_id, "created_by_id": order.created_by_id,
        "responsible_id": order.responsible_id, "responsible_name": order.responsible_name,
        "state": order.state, "version": order.version, "bill_requested_at": order.bill_requested_at,
        "subtotal_minor": subtotal, "discount_bp": order.discount_bp,
        "total_minor": order.closed_total_minor if order.closed_total_minor is not None else total,
        "guests": guests, "lines": line_details,
        "sections": [{"guest_no": guest, "subtotal_minor": amount} for guest, amount in subtotals.items()],
    }


def open_orders(module, channel=None):
    orders = SalesOrder.objects.filter(state=SalesOrder.State.OPEN).order_by("-id")
    if module == "Waiter":
        if channel == SalesOrder.Channel.TAKEAWAY:
            raise PermissionDenied("Заказы навынос доступны в POS.")
        orders = orders.filter(channel=SalesOrder.Channel.DINE_IN)
    if channel is not None:
        orders = orders.filter(channel=channel)
    return orders


def bill_data(order):
    lines = list(dal.order_lines(order.pk).exclude(state=OrderLine.State.CANCELLED))
    modifiers = group_modifiers([order.pk])
    subtotal, total = totals(lines, modifiers, order.discount_bp)
    sections = {guest: [] for guest in OrderGuest.objects.filter(order=order, removed_at__isnull=True)
                .order_by("guest_no").values_list("guest_no", flat=True)}
    for line in lines:
        mods = modifiers[order.pk, line.line_no]
        sections.setdefault(line.guest_no, []).append({
            "item_name": line.item_name, "variant_name": line.variant_name, "quantity": line.quantity,
            "base_price_minor": line.base_price_minor, "line_total_minor": line_total(line, mods),
            "modifiers": [{"group_name": mod.group_name, "modifier_name": mod.modifier_name,
                           "quantity": mod.quantity, "extra_minor": mod.extra_minor} for mod in mods if mod.extra_minor],
        })
    return {
        "order_id": order.pk, "version": order.version, "responsible_name": order.responsible_name,
        "sections": [{"guest_no": guest, "subtotal_minor": sum(line["line_total_minor"] for line in items),
                      "lines": items} for guest, items in sections.items()],
        "subtotal_minor": subtotal, "discount_bp": order.discount_bp,
        "total_minor": order.closed_total_minor if order.closed_total_minor is not None else total,
    }


def sale_data(order):
    if order.state != SalesOrder.State.CLOSED:
        raise NotFound("Продажа не найдена.")
    return {**bill_data(order), "closed_at": order.closed_at, "payment": payment_data(order)}


def payment_data(order):
    payment = Payment.objects.filter(order=order).first()
    return None if payment is None else {
        "method": payment.method, "cash_minor": payment.cash_minor, "card_minor": payment.card_minor,
        "cash_received_minor": payment.cash_received_minor,
        "change_minor": payment.cash_received_minor - payment.cash_minor, "paid_at": payment.paid_at,
    }


def floor_data(employee, mine):
    if mine and employee.role != Employee.Role.WAITER:
        raise PermissionDenied("Фильтр доступен официанту.")
    tables = DiningTable.objects.filter(archived_at__isnull=True).order_by("id")
    orders = {order.table_id: order for order in SalesOrder.objects.filter(
        table__in=tables, state=SalesOrder.State.OPEN,
    )}
    order_ids = [order.pk for order in orders.values()]
    lines_by_order = defaultdict(list)
    for line in OrderLine.objects.filter(order_id__in=order_ids).exclude(state="CANCELLED"):
        lines_by_order[line.order_id].append(line)
    modifiers = group_modifiers(order_ids)
    guests = defaultdict(int)
    for order_id in OrderGuest.objects.filter(
        order_id__in=order_ids, removed_at__isnull=True,
    ).values_list("order_id", flat=True):
        guests[order_id] += 1
    first_sent = {}
    for order_id, sent_at in KitchenBatch.objects.filter(order_id__in=order_ids).order_by("sent_at").values_list(
        "order_id", "sent_at",
    ):
        first_sent.setdefault(order_id, sent_at)
    result = []
    for table in tables:
        order = orders.get(table.pk)
        if mine and (order is None or order.responsible_id != employee.pk):
            continue
        info = {"id": table.pk, "label": table.label, "grid_col": table.grid_col, "grid_row": table.grid_row,
                "status": "FREE", "order": None}
        if order:
            lines = lines_by_order[order.pk]
            if order.bill_requested_at:
                status = "BILL_REQUESTED"
            elif not lines or any(line.state == OrderLine.State.DRAFT for line in lines):
                status = "TAKING_ORDER"
            else:
                status = "SENT"
            _, total = totals(lines, modifiers, order.discount_bp)
            info.update(status=status, order={
                "id": order.pk, "version": order.version, "responsible_id": order.responsible_id,
                "responsible_name": order.responsible_name, "guest_count": guests[order.pk],
                "total_minor": total, "first_sent_at": first_sent.get(order.pk),
            })
        result.append(info)
    return result


def kitchen_data(**batch_filter):
    pending = OrderLine.objects.filter(order_id=OuterRef("order_id"), batch_no=OuterRef("batch_no"), state="QUEUED")
    batches = list(KitchenBatch.objects.filter(order__state=SalesOrder.State.OPEN, **batch_filter).filter(Exists(pending))
                   .select_related("order__table").order_by("sent_at", "order_id", "batch_no"))
    keys = {(batch.order_id, batch.batch_no) for batch in batches}
    order_ids = {order_id for order_id, _ in keys}
    by_batch = defaultdict(list)
    modifiers = group_modifiers(order_ids)
    now = timezone.now()
    for line in OrderLine.objects.filter(order_id__in=order_ids).order_by("course_no", "line_no"):
        if (line.order_id, line.batch_no) in keys:
            by_batch[line.order_id, line.batch_no].append(line)
    return [
        {"order_id": batch.order_id, "batch_no": batch.batch_no, "version": batch.order.version,
         "table_label": batch.order.table.label if batch.order.table else None,
         "channel": batch.order.channel, "responsible_name": batch.order.responsible_name,
         "sent_at": batch.sent_at, "lines": [
             line_data(line, modifiers[line.order_id, line.line_no], batch.sent_at, now=now)
             for line in by_batch[batch.order_id, batch.batch_no]
         ]}
        for batch in batches
    ]
