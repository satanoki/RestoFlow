from calendar import monthrange
from collections import defaultdict
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import F, Q
from django.utils import timezone

from .history_queries import MOSCOW, date_bounds
from .models import OrderGuest, OrderLine, SalesOrder
from .order_queries import group_modifiers, line_total


def period_dates(period="today", start=None, end=None):
    if start is not None:
        return start, end
    today = timezone.localdate(timezone=MOSCOW)
    if period == "week":
        monday = today - timedelta(days=today.weekday())
        return monday, monday + timedelta(days=6)
    if period == "month":
        return today.replace(day=1), today.replace(day=monthrange(today.year, today.month)[1])
    day = today - timedelta(days=1) if period == "yesterday" else today
    return day, day


def rounded_ratio(numerator, denominator):
    return (2 * numerator + denominator) // (2 * denominator) if denominator else 0


def closed_sales(lower, upper):
    return SalesOrder.objects.filter(
        state="CLOSED", closed_at__gte=lower, closed_at__lt=upper,
    ).filter(
        Q(closed_total_minor=0, payment__isnull=True) |
        Q(closed_total_minor__gt=0, payment__amount_minor=F("closed_total_minor"))
    )


@transaction.atomic
def report(**filters):
    start, end = period_dates(**filters)
    lower, upper = date_bounds(start, end)
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")

    orders = closed_sales(lower, upper)
    guests = OrderGuest.objects.filter(order_id__in=orders, removed_at=None).count()
    by_person = {}
    chart = defaultdict(int)
    revenue = cash = card = sales = 0
    sales_rows = orders.select_related("created_by", "payment").only(
        "closed_at", "closed_total_minor", "responsible_id", "responsible_name",
        "created_by__display_name", "payment__cash_minor", "payment__card_minor",
    ).order_by("closed_at", "pk")
    for order in sales_rows.iterator():
        amount = order.closed_total_minor
        sales += 1
        revenue += amount
        if amount:
            cash += order.payment.cash_minor
            card += order.payment.card_minor
        moment = order.closed_at.astimezone(MOSCOW)
        bucket = moment.strftime("%H:00") if start == end else moment.date().isoformat()
        chart[bucket] += amount
        employee_id = order.responsible_id or order.created_by_id
        row = by_person.setdefault(employee_id, {"employee_id": employee_id, "sales": 0, "revenue_minor": 0})
        row["name"] = order.responsible_name or order.created_by.display_name
        row["sales"] += 1
        row["revenue_minor"] += amount

    # Aggregate lines separately so guests, quantities and modifiers cannot multiply payments.
    sold = OrderLine.objects.filter(order_id__in=orders).exclude(state="CANCELLED")
    options = group_modifiers(orders)
    dishes = {}
    subtotal = 0
    for line in sold.select_related("variant").order_by("order__closed_at", "order_id", "line_no").iterator():
        subtotal += line_total(line, options[line.order_id, line.line_no])
        item_id = line.variant.item_id
        dish = dishes.setdefault(item_id, {"item_id": item_id, "quantity": 0})
        dish["name"] = line.item_name
        dish["quantity"] += line.quantity

    cancelled = OrderLine.objects.filter(state="CANCELLED", batch_no__isnull=False,
                                         cancelled_at__gte=lower, cancelled_at__lt=upper)
    extras = group_modifiers(cancelled.values("order_id"))
    cancellations = sum(line_total(line, extras[line.order_id, line.line_no]) for line in cancelled.iterator())
    cash_share = rounded_ratio(cash * 10000, revenue)
    return {
        "start": start, "end": end, "revenue_minor": revenue, "sales": sales, "guests": guests,
        "average_minor": rounded_ratio(revenue, sales), "cash_minor": cash, "card_minor": card,
        "cash_bp": cash_share, "card_bp": 10000 - cash_share if revenue else 0,
        "discount_minor": subtotal - revenue, "cancelled_minor": cancellations,
        "chart": [{"bucket": key, "revenue_minor": value} for key, value in chart.items()],
        "employees": sorted(by_person.values(), key=lambda row: row["employee_id"]),
        "dishes": sorted(dishes.values(), key=lambda row: (-row["quantity"], row["item_id"])),
    }
