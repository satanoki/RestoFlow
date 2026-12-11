import json
from hashlib import sha256

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from . import dal
from .api_errors import Conflict
from .models import (
    AuditEvent, Employee, IdempotentCommand, KitchenBatch, LineModifier, MenuVariant,
    OrderGuest, OrderLine, Payment, SalesOrder,
)
from .order_queries import BIGINT_MAX, INT_MAX, bill_data, checked_minor, get_order, group_modifiers, totals


@transaction.atomic
def execute(actor, operation, key, target, payload, action, status_code):
    encoded = json.dumps([target, payload], sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    request_hash = sha256(encoded).hexdigest()
    dal.lock_command(actor.pk, operation, key)
    try:
        command = dal.get_receipt(actor.pk, operation, key)
    except IdempotentCommand.DoesNotExist:
        command = None
    if command:
        if command.request_hash != request_hash:
            raise Conflict("Этот UUID уже использован для другого запроса.")
        return command.status_code, command.receipt

    order, extra, subject_type, subject, action_name = action()
    receipt = {"order_id": order.pk, "version": order.version, **extra}
    AuditEvent.objects.create(
        actor=actor, order=order, action=action_name, subject_type=subject_type, subject_ref=str(subject),
        after_state={"version": order.version, **extra},
    )
    IdempotentCommand.objects.create(
        actor=actor, operation=operation, request_key=key, request_hash=request_hash,
        order=order, status_code=status_code, receipt=receipt,
    )
    return status_code, receipt


def open_table(actor, table_id, responsible_id=None):
    tables = dal.lock_tables([table_id])
    if not tables or tables[0].archived_at is not None:
        raise NotFound("Стол не найден.")
    if actor.role == Employee.Role.WAITER:
        if responsible_id is not None:
            raise ValidationError({"responsible_id": "Официант назначается автоматически."})
        responsible = actor
    else:
        responsible = Employee.objects.filter(pk=responsible_id, role=Employee.Role.WAITER, is_active=True).first()
        if responsible is None:
            raise ValidationError({"responsible_id": "Укажите действующего официанта."})
    if SalesOrder.objects.filter(table_id=table_id, state=SalesOrder.State.OPEN).exists():
        raise Conflict("Стол уже занят.")
    try:
        with transaction.atomic():
            order = SalesOrder.objects.create(
                channel=SalesOrder.Channel.DINE_IN, table_id=table_id, created_by=actor, responsible=responsible,
                responsible_name=responsible.display_name, state=SalesOrder.State.OPEN,
            )
    except IntegrityError as error:
        if getattr(getattr(error.__cause__, "diag", None), "constraint_name", None) == "sales_order_one_open_per_table":
            raise Conflict("Стол уже занят.") from error
        raise
    OrderGuest.objects.create(order=order, guest_no=1)
    return order, {"guest_no": 1, "responsible_id": responsible.pk}, "order", order.pk, "ORDER_OPENED"


def locked_open_order(order_id, expected_version, module, *, editable=False):
    order = get_order(order_id, locked=True)
    if order.channel == SalesOrder.Channel.TAKEAWAY and module == "Waiter":
        raise NotFound("Заказ не найден.")
    if order.state != SalesOrder.State.OPEN or order.version != expected_version:
        raise Conflict("Заказ закрыт или его версия изменилась.")
    if editable and order.bill_requested_at:
        raise Conflict("Сначала отмените действующий пречек.")
    return order


def next_number(number):
    if number > INT_MAX:
        raise Conflict("Исчерпан диапазон номеров заказа.")
    return number


def advance(order, **changes):
    if order.version == BIGINT_MAX:
        raise Conflict("Исчерпан диапазон версий заказа.")
    for field, value in changes.items():
        setattr(order, field, value)
    order.version += 1
    order.save(update_fields=["version", *changes])


def active_guest(order_id, guest_no):
    if guest_no is None:
        return
    try:
        if dal.get_guest(order_id, guest_no).removed_at is None:
            return
    except OrderGuest.DoesNotExist:
        pass
    raise ValidationError({"guest_no": "Активный гость этого заказа не найден."})


def validate_selection(variant, selected, *, sending=False):
    item = variant.item
    error_cls = Conflict if sending else ValidationError
    if item.category.archived_at or item.archived_at or variant.archived_at or not (
        item.is_available and variant.is_available
    ):
        raise error_cls("Блюдо или вариант недоступны.")
    snapshots = []
    matched = set()
    for group in variant.modifier_groups.all():
        if group.archived_at:
            continue
        chosen = []
        for option in group.options.all():
            if option.pk not in selected:
                continue
            qty = selected[option.pk]
            if option.archived_at or not option.is_available or not 1 <= qty <= option.max_quantity:
                raise error_cls("Модификатор недоступен или превышено его количество.")
            chosen.append((group, option, qty))
            matched.add(option.pk)
        if not group.min_choices <= len(chosen) <= group.max_choices:
            raise error_cls("Нарушены границы выбора в группе модификаторов.")
        snapshots.extend(chosen)
    if matched != selected.keys():
        raise error_cls("Модификатор не принадлежит выбранному варианту.")
    return snapshots


def add_line(order_id, version, module, *, variant_id, guest_no, quantity, course_no, comment, modifiers):
    order = locked_open_order(order_id, version, module, editable=True)
    active_guest(order.pk, guest_no)
    try:
        item_id = MenuVariant.objects.values_list("item_id", flat=True).get(pk=variant_id)
        dal.lock_menu_items([item_id])
        variant = dal.get_variant(variant_id)
    except MenuVariant.DoesNotExist as error:
        raise NotFound("Вариант блюда не найден.") from error
    selected = {modifier["id"]: modifier["quantity"] for modifier in modifiers}
    snapshots = validate_selection(variant, selected)
    existing_modifiers = group_modifiers([order.pk])
    signature = sorted((option.pk, group.name, option.name, option.extra_minor, qty)
                       for group, option, qty in snapshots)
    matching = dal.draft_lines(order.pk).filter(
        guest_no=guest_no, variant=variant, item_name=variant.item.name, variant_name=variant.name,
        base_price_minor=variant.price_minor, course_no=course_no, comment=comment,
    )
    for line in matching:
        old_signature = [(mod.modifier_id, mod.group_name, mod.modifier_name, mod.extra_minor, mod.quantity)
                         for mod in existing_modifiers[order.pk, line.line_no]]
        if old_signature == signature:
            if line.quantity + quantity > INT_MAX:
                raise ValidationError({"quantity": "Общее количество превышает допустимый диапазон."})
            line.quantity += quantity
            line.save(update_fields=["quantity"])
            break
    else:
        line = OrderLine.objects.create(
            order=order, line_no=next_number(dal.next_line_no(order.pk)), guest_no=guest_no, variant=variant,
            item_name=variant.item.name, variant_name=variant.name, base_price_minor=variant.price_minor,
            quantity=quantity, course_no=course_no, comment=comment, state=OrderLine.State.DRAFT,
        )
        LineModifier.objects.bulk_create([
            LineModifier(order_id=order.pk, line_no=line.line_no, modifier=option, group_name=group.name,
                         modifier_name=option.name, extra_minor=option.extra_minor, quantity=qty)
            for group, option, qty in snapshots
        ])
    totals(list(dal.order_lines(order.pk)), group_modifiers([order.pk]), order.discount_bp)
    advance(order)
    return order, {"line_no": line.line_no}, "line", line.line_no, "LINE_ADDED"


def send_batch(actor, order_id, version, module, line_nos):
    order = locked_open_order(order_id, version, module, editable=True)
    lines = list(dal.draft_lines(order.pk).filter(line_no__in=line_nos).select_related("variant"))
    if len(lines) != len(line_nos):
        raise Conflict("Отправить можно только выбранные черновики этого заказа.")
    dal.lock_menu_items({line.variant.item_id for line in lines})
    mods = group_modifiers([order.pk])
    variants = {pk: dal.get_variant(pk) for pk in {line.variant_id for line in lines}}
    for line in lines:
        active_guest(order.pk, line.guest_no)
        validate_selection(variants[line.variant_id], {mod.modifier_id: mod.quantity
                           for mod in mods[order.pk, line.line_no]}, sending=True)
    now = timezone.now()
    batch = KitchenBatch.objects.create(
        order=order, batch_no=next_number(dal.next_batch_no(order.pk)), sent_by=actor, sent_at=now,
    )
    for line in lines:
        line.batch_no = batch.batch_no
        line.state = OrderLine.State.QUEUED
        line.course_released_at = now if line.course_no == 0 else None
    OrderLine.objects.bulk_update(lines, ["batch_no", "state", "course_released_at"])
    advance(order)
    return order, {"batch_no": batch.batch_no, "line_nos": sorted(line_nos)}, "batch", batch.batch_no, "BATCH_SENT"


def release_course(order_id, version, module, course_no):
    order = locked_open_order(order_id, version, module)
    lines = dal.order_lines(order.pk).filter(course_no=course_no, state=OrderLine.State.QUEUED,
                                             course_released_at__isnull=True)
    numbers = list(lines.values_list("line_no", flat=True))
    if not numbers:
        raise Conflict("Нет ожидающих строк этого курса.")
    lines.update(course_released_at=timezone.now())
    advance(order)
    return order, {"course_no": course_no, "line_nos": numbers}, "course", course_no, "COURSE_RELEASED"


def change_line(order_id, version, module, line_no, target, expected):
    order = locked_open_order(order_id, version, module)
    try:
        line = dal.get_line(order.pk, line_no)
    except OrderLine.DoesNotExist as error:
        raise NotFound("Строка не найдена.") from error
    if line.state != expected or line.course_released_at is None:
        raise Conflict("Переход из текущего состояния строки недопустим.")
    if expected == OrderLine.State.QUEUED:
        line.ready_at = timezone.now()
        timestamp_field, event = "ready_at", "LINE_READY"
    else:
        line.served_at = timezone.now() if target == OrderLine.State.SERVED else None
        timestamp_field, event = "served_at", "LINE_SERVED" if line.served_at else "SERVE_CORRECTED"
    line.state = target
    line.save(update_fields=["state", timestamp_field])
    advance(order)
    return order, {"line_no": line_no, "state": target}, "line", line_no, event


def set_bill(order_id, version, module, *, request):
    order = locked_open_order(order_id, version, module)
    if request:
        if order.bill_requested_at or dal.draft_lines(order.pk).exists() or not dal.order_lines(order.pk).filter(
            state__in=(OrderLine.State.QUEUED, OrderLine.State.READY, OrderLine.State.SERVED),
        ).exists():
            raise Conflict("Для пречека нужны отправленные строки, без черновиков и активного пречека.")
    elif order.bill_requested_at is None:
        raise Conflict("У заказа нет активного пречека.")
    advance(order, bill_requested_at=timezone.now() if request else None)
    extra = {"total_minor": bill_data(order)["total_minor"]} if request else {}
    return order, extra, "order", order.pk, "BILL_REQUESTED" if request else "BILL_CANCELLED"


def close_order(actor, order_id, version, module, *, expected_total_minor, method, cash_minor, card_minor,
                cash_received_minor):
    order = locked_open_order(order_id, version, module)
    if order.table_id is not None:
        dal.lock_tables([order.table_id])
    lines = list(dal.order_lines(order.pk).exclude(state=OrderLine.State.CANCELLED))
    if order.bill_requested_at is None or not lines or any(line.state != OrderLine.State.SERVED for line in lines):
        raise Conflict("Для оплаты нужен активный пречек и подача всех действующих строк.")
    _, total = totals(lines, group_modifiers([order.pk]), order.discount_bp)
    if total != expected_total_minor:
        raise Conflict("Итог изменился. Получите актуальный пречек.")
    checked_minor(cash_minor + card_minor)
    if cash_minor + card_minor != total or cash_received_minor < cash_minor or (
        cash_minor == 0 and cash_received_minor != 0
    ):
        raise ValidationError({"payment": "Части оплаты или полученные наличные не соответствуют итогу."})
    if total == 0:
        if method is not None:
            raise ValidationError({"method": "При нулевом итоге способ оплаты не указывается."})
    else:
        expected_method = Payment.Method.MIXED if cash_minor and card_minor else (
            Payment.Method.CASH if cash_minor else Payment.Method.CASHLESS
        )
        if method != expected_method:
            raise ValidationError({"method": "Способ оплаты не соответствует суммам."})
    now = timezone.now()
    if total:
        Payment.objects.create(order=order, amount_minor=total, cash_minor=cash_minor, card_minor=card_minor,
                               cash_received_minor=cash_received_minor, method=method, paid_at=now, received_by=actor)
    advance(order, state=SalesOrder.State.CLOSED, closed_at=now, closed_total_minor=total)
    return order, {"total_minor": total, "change_minor": cash_received_minor - cash_minor,
                   "state": SalesOrder.State.CLOSED}, "order", order.pk, "ORDER_CLOSED"
