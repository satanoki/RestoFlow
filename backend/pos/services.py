from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from .models import Dish, Employee, Order, OrderEvent, OrderItem

S = Order.Status
NEXT_STATUS = {
    S.NEW: S.ACCEPTED, S.ACCEPTED: S.COOKING, S.COOKING: S.READY,
    S.READY: S.SERVED, S.SERVED: S.COMPLETED,
}
TERMINAL = (S.COMPLETED, S.CANCELLED)
EDITABLE = (S.NEW, S.ACCEPTED)


class Conflict(APIException):
    status_code = 409
    default_detail = "Заказ изменился. Обновите данные и повторите действие."


def employee_role(user):
    return Employee.Role.ADMIN if user.is_superuser else user.role


def replace_items(order, items):
    prices = {item.dish_id: (item.name, item.price) for item in order.items.all()}
    dishes = Dish.objects.in_bulk({item["dish"] for item in items})
    rows = []
    for item in items:
        dish = dishes.get(item["dish"])
        if dish is None or (not dish.available and dish.pk not in prices):
            raise ValidationError("Одно из блюд недоступно.")
        name, price = prices.get(dish.pk, (dish.name, dish.price))
        rows.append(OrderItem(order=order, dish=dish, name=name, price=price,
                              quantity=item["quantity"], comment=item.get("comment", "")))
    order.items.all().delete()
    OrderItem.objects.bulk_create(rows)
    order.total = sum(row.price * row.quantity for row in rows)


@transaction.atomic
def create_order(user, *, table, items, comment, request_id):
    existing = Order.objects.filter(request_id=request_id, employee=user).first()
    if existing:
        return existing, False
    if Order.objects.filter(request_id=request_id).exists():
        raise Conflict("Этот идентификатор заказа уже использован.")
    if table and Order.objects.filter(table=table).exclude(status__in=TERMINAL).exists():
        raise Conflict("За этим столом уже есть активный заказ.")
    order = Order.objects.create(employee=user, table=table, comment=comment, request_id=request_id)
    replace_items(order, items)
    order.save(update_fields=["total"])
    OrderEvent.objects.create(order=order, employee=user, action=order.status)
    return order, True


@transaction.atomic
def update_order(order_id, user, version, *, action, **data):
    order = Order.objects.get(pk=order_id)
    if order.version != version:
        raise Conflict()
    if order.status in TERMINAL:
        raise Conflict("Заказ уже закрыт.")
    if action == "edit":
        if order.status not in EDITABLE:
            raise Conflict("Изменения возможны до начала приготовления.")
        replace_items(order, data["items"])
        order.comment = data["comment"]
    elif action == "payment":
        if order.status != S.SERVED or order.paid_at:
            raise Conflict("Оплату можно провести один раз после выдачи.")
        order.payment = data["payment"]
        order.paid_at = timezone.now()
    elif action == "status":
        target = data["status"]
        if target == S.CANCELLED:
            if order.paid_at:
                raise Conflict("Оплаченный заказ нельзя отменить.")
        elif target != NEXT_STATUS.get(order.status):
            raise Conflict("Такой переход статуса невозможен.")
        if target == S.COMPLETED:
            if not order.paid_at:
                raise Conflict("Сначала зафиксируйте оплату.")
            order.completed_at = timezone.now()
        order.status = target
        action = target
    order.version += 1
    order.save()
    OrderEvent.objects.create(order=order, employee=user, action=action)
    return order
