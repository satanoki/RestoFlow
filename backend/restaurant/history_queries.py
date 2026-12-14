from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Q
from rest_framework.exceptions import NotFound

from .models import Employee, SalesOrder
from .order_queries import order_details, payment_data


MOSCOW = ZoneInfo("Europe/Moscow")


def date_bounds(start, end):
    return (datetime.combine(start, time.min, MOSCOW),
            datetime.combine(end + timedelta(days=1), time.min, MOSCOW))


def history(actor, module, *, start=None, end=None, order_id=None, **filters):
    rows = SalesOrder.objects.filter(state__in=("CLOSED", "CANCELLED"))
    if actor.role == Employee.Role.WAITER:
        scope = Q(responsible=actor)
        if module == "POS":
            scope |= Q(channel="TAKEAWAY", created_by=actor)
        rows = rows.filter(scope)
    if start:
        lower, upper = date_bounds(start, end)
        rows = rows.filter(Q(closed_at__gte=lower, closed_at__lt=upper) |
                           Q(cancelled_at__gte=lower, cancelled_at__lt=upper))
    if order_id is not None:
        rows = rows.filter(pk=order_id)
    return rows.filter(**filters).order_by("-id")


def history_order(actor, module, order_id):
    order = history(actor, module, order_id=order_id).first()
    if order is None:
        raise NotFound("Заказ не найден.")
    return order


def history_details(order):
    return {**order_details(order), "closed_at": order.closed_at, "cancelled_at": order.cancelled_at,
            "payment": payment_data(order)}
