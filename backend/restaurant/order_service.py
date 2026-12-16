import json
from hashlib import sha256

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from . import dal
from .access import require_current_access
from .api_errors import Conflict
from .models import (
    AuditEvent,
    Employee,
    IdempotentCommand,
    KitchenBatch,
    LineModifier,
    MenuVariant,
    OrderGuest,
    OrderLine,
    Payment,
    SalesOrder,
)
from .order_queries import (
    BIGINT_MAX,
    INT_MAX,
    bill_data,
    checked_minor,
    get_order,
    group_modifiers,
    line_total,
    require_order_channel,
    require_order_scope,
    totals,
)


def line_audit_state(order_id, line_no):
    line = dal.order_lines(order_id).filter(line_no=line_no).values(
        "line_no", "guest_no", "variant_id", "quantity", "course_no", "comment", "state", "base_price_minor", "batch_no",
    ).first()
    if line is not None:
        line["modifiers"] = list(dal.line_modifiers(order_id, line_no).values(
            "modifier_id", "quantity", "extra_minor",
        ))
    return line


def begin_command(actor, operation, key, target, payload):
    encoded = json.dumps([target, payload], sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    request_hash = sha256(encoded).hexdigest()
    dal.lock_command(actor.pk, operation, key)
    try:
        command = dal.get_receipt(actor.pk, operation, key)
    except IdempotentCommand.DoesNotExist:
        command = None
    return command, request_hash


def require_expected_fields(current, expected):
    if expected is not None and any(current[field] != value for field, value in expected.items()):
        raise Conflict("Запись изменилась. Закройте форму и откройте актуальную запись.")


def record_command(actor, operation, key, request_hash, status_code, receipt, *,
                   order=None, action_name, subject_type, subject, before, after, reason=None):
    AuditEvent.objects.create(
        actor=actor, order=order, action=action_name, subject_type=subject_type, subject_ref=str(subject),
        reason=reason, before_state=before, after_state=after,
    )
    IdempotentCommand.objects.create(
        actor=actor, operation=operation, request_key=key, request_hash=request_hash,
        order=order, status_code=status_code, receipt=receipt,
    )
    return status_code, receipt


@transaction.atomic
def execute(actor, module, operation, key, target, payload, action, status_code, *, authorize=None):
    command, request_hash = begin_command(actor, operation, key, target, payload)
    order_id = target.get("order_id")
    if order_id is None and command:
        order_id = command.order_id
    order = get_order(order_id, locked=True) if order_id is not None else None
    if order is not None:
        if command:
            payment_module = command.receipt.get("_payment_module") if operation == "close" else None
            if payment_module is None:
                require_order_scope(order, actor, module)
            else:
                # The receipt is already scoped to the executor, operation, and UUID.
                require_order_channel(order, module)
                if payment_module != module:
                    raise NotFound("Квитанция оплаты не найдена.")
            if (
                module == "Kitchen" and order.state != SalesOrder.State.OPEN
                and (order.state != SalesOrder.State.CLOSED or command.order_id != order.pk
                     or operation not in {"ready", "batch_ready"})
            ):
                raise NotFound("Заказ не найден.")
        else:
            # A new command on a terminal order keeps the existing state-conflict response.
            require_order_channel(order, module)
        if authorize:
            authorize(order)
    if command:
        require_current_access(actor)
        if command.request_hash != request_hash:
            raise Conflict("Этот UUID уже использован для другого запроса.")
        return command.status_code, command.receipt

    before = None
    if order is not None:
        before = {
            "version": order.version, "state": order.state, "table_id": order.table_id,
            "responsible_id": order.responsible_id, "responsible_name": order.responsible_name,
            "discount_bp": order.discount_bp,
        }
        if operation == "batch_ready":
            before.update(batch_no=target["batch_no"], line_nos=payload["line_nos"], line_state=OrderLine.State.QUEUED)
        if "line_no" in target:
            before["line"] = line_audit_state(order.pk, target["line_no"])
    order, extra, subject_type, subject, action_name = action(order)
    receipt = {"order_id": order.pk, "version": order.version, **extra}
    if operation == "close":
        receipt["_payment_module"] = module
    after = {"version": order.version, **extra}
    if operation == "batch_ready":
        after["line_state"] = OrderLine.State.READY
    if subject_type == "line":
        after["line"] = line_audit_state(order.pk, subject)
        if extra.get("line_no") != subject:
            after["result_line"] = line_audit_state(order.pk, extra["line_no"])
    return record_command(actor, operation, key, request_hash, status_code, receipt, order=order,
                          action_name=action_name, subject_type=subject_type, subject=subject,
                          before=before, after=after, reason=payload.get("reason"))


def active_waiter(responsible_id):
    responsible = dal.lock_employee(responsible_id)
    if not responsible or not responsible.is_active or responsible.role != Employee.Role.WAITER:
        raise ValidationError({"responsible_id": "Укажите действующего официанта."})
    return responsible


def open_takeaway(actor):
    order = SalesOrder.objects.create(
        channel=SalesOrder.Channel.TAKEAWAY, created_by=actor, state=SalesOrder.State.OPEN,
    )
    OrderGuest.objects.create(order=order, guest_no=1)
    return order, {"guest_no": 1, "responsible_id": None}, "order", order.pk, "ORDER_OPENED"


def open_table(actor, table_id, responsible_id=None):
    tables = dal.lock_tables([table_id])
    if not tables or tables[0].archived_at is not None:
        raise NotFound("Стол не найден.")
    if actor.role == Employee.Role.WAITER:
        if responsible_id is not None:
            raise ValidationError({"responsible_id": "Официант назначается автоматически."})
        responsible = active_waiter(actor.pk)
        require_current_access(actor)
    else:
        responsible = active_waiter(responsible_id)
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


def require_open_order(order, expected_version, *, editable=False):
    if order.state != SalesOrder.State.OPEN or order.version != expected_version:
        raise Conflict("Заказ закрыт или его версия изменилась.")
    if editable and order.bill_requested_at:
        raise Conflict("Сначала отмените действующий пречек.")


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


def selection_snapshots(variant_id, modifiers):
    try:
        item_id = MenuVariant.objects.values_list("item_id", flat=True).get(pk=variant_id)
        dal.lock_menu_items([item_id])
        variant = dal.get_variant(variant_id)
    except MenuVariant.DoesNotExist as error:
        raise NotFound("Вариант блюда не найден.") from error
    selected = {modifier["id"]: modifier["quantity"] for modifier in modifiers}
    snapshots = [
        LineModifier(modifier=option, group_name=group.name, modifier_name=option.name,
                     extra_minor=option.extra_minor, quantity=qty)
        for group, option, qty in validate_selection(variant, selected)
    ]
    return variant, snapshots


def modifier_signature(modifiers):
    return sorted((mod.modifier_id, mod.group_name, mod.modifier_name, mod.extra_minor, mod.quantity)
                  for mod in modifiers)


def matching_draft(line, modifiers):
    candidates = dal.draft_lines(line.order_id).filter(
        guest_no=line.guest_no, variant_id=line.variant_id, item_name=line.item_name,
        variant_name=line.variant_name, base_price_minor=line.base_price_minor,
        course_no=line.course_no, comment=line.comment,
    )
    if line.line_no is not None:
        candidates = candidates.exclude(line_no=line.line_no)
    existing = group_modifiers([line.order_id])
    signature = modifier_signature(modifiers)
    return next((candidate for candidate in candidates
                 if modifier_signature(existing[line.order_id, candidate.line_no]) == signature), None)


def increase_quantity(line, quantity):
    if line.quantity + quantity > INT_MAX:
        raise ValidationError({"quantity": "Общее количество превышает допустимый диапазон."})
    line.quantity += quantity
    line.save(update_fields=["quantity"])


def insert_modifiers(line, modifiers):
    for modifier in modifiers:
        modifier.order_id = line.order_id
        modifier.line_no = line.line_no
    LineModifier.objects.bulk_create(modifiers)


def check_expected_price(line, modifiers, expected_unit_minor):
    if expected_unit_minor is not None and line_total(line, modifiers) != expected_unit_minor * line.quantity:
        raise Conflict("Цена позиции изменилась. Проверьте стоимость перед сохранением.", code="price_changed")


def put_draft(order, *, variant_id, guest_no, quantity, course_no, comment, modifiers, merge=True,
              expected_unit_minor=None):
    active_guest(order.pk, guest_no)
    variant, snapshots = selection_snapshots(variant_id, modifiers)
    line = OrderLine(
        order=order, guest_no=guest_no, variant=variant, item_name=variant.item.name, variant_name=variant.name,
        base_price_minor=variant.price_minor, quantity=quantity, course_no=course_no, comment=comment,
        state=OrderLine.State.DRAFT,
    )
    check_expected_price(line, snapshots, expected_unit_minor)
    matching = matching_draft(line, snapshots) if merge else None
    if matching is not None:
        increase_quantity(matching, quantity)
        return matching
    line.line_no = next_number(dal.next_line_no(order.pk))
    line.save(force_insert=True)
    insert_modifiers(line, snapshots)
    return line


def check_order_totals(order):
    totals(list(dal.order_lines(order.pk)), group_modifiers([order.pk]), order.discount_bp)


def add_line(order, version, **selection):
    require_open_order(order, version, editable=True)
    line = put_draft(order, **selection)
    check_order_totals(order)
    advance(order)
    return order, {"line_no": line.line_no}, "line", line.line_no, "LINE_ADDED"


def add_guest(order, version):
    require_open_order(order, version, editable=True)
    number = next_number(dal.next_guest_no(order.pk))
    OrderGuest.objects.create(order=order, guest_no=number)
    advance(order)
    return order, {"guest_no": number}, "guest", number, "GUEST_ADDED"


def remove_guest(order, version, guest_no):
    require_open_order(order, version, editable=True)
    guests = OrderGuest.objects.filter(order=order, removed_at__isnull=True)
    guest = guests.filter(guest_no=guest_no).first()
    if guest is None:
        raise NotFound("Активный гость не найден.")
    if not guests.exclude(guest_no=guest_no).exists() or dal.order_lines(order.pk).filter(
        guest_no=guest_no,
    ).exclude(state=OrderLine.State.CANCELLED).exists():
        raise Conflict("Можно удалить только пустого гостя, если останется хотя бы один гость.")
    guest.removed_at = timezone.now()
    guest.save(update_fields=["removed_at"])
    advance(order)
    return order, {"guest_no": guest_no}, "guest", guest_no, "GUEST_REMOVED"


def require_admin_pos(actor, module):
    if actor.role != Employee.Role.ADMIN or module != "POS":
        raise PermissionDenied("Операция доступна администратору в POS.")


def require_cancel_permission(actor, module, order):
    was_sent = KitchenBatch.objects.filter(order=order).exists()
    if was_sent:
        require_admin_pos(actor, module)
    return was_sent


def require_reason(reason, message="Укажите причину."):
    if not reason:
        raise ValidationError({"reason": message})


def cancel_lines(lines, moment):
    lines.update(state=OrderLine.State.CANCELLED, cancelled_at=moment)


def cancel_open_order(order, moment, *, actor, module, reason):
    if require_cancel_permission(actor, module, order):
        require_reason(reason, "Укажите причину в команде отмены заказа.")
    if order.table_id is not None:
        dal.lock_tables([order.table_id])
    advance(order, state=SalesOrder.State.CANCELLED, cancelled_at=moment)


def remove_line(order, line, *, actor, module, reason=None):
    active = dal.order_lines(order.pk).exclude(state=OrderLine.State.CANCELLED)
    moment = timezone.now()
    if line.batch_no is not None:
        require_reason(reason)
    if active.exclude(line_no=line.line_no).exists():
        advance(order)
    else:
        cancel_open_order(order, moment, actor=actor, module=module, reason=reason)
    cancel_lines(active.filter(line_no=line.line_no), moment)
    extra = {"line_no": line.line_no, "state": OrderLine.State.CANCELLED, "order_state": order.state}
    return order, extra, "line", line.line_no, "LINE_CANCELLED"


def delete_line(order, version, line_no, *, actor, module, sent=False, reason=None):
    require_open_order(order, version, editable=True)
    line = get_line(order, line_no)
    if line.state == OrderLine.State.CANCELLED:
        raise Conflict("Строка уже отменена.")
    if sent != (line.batch_no is not None):
        raise Conflict("Команда не подходит для текущего состояния строки.")
    return remove_line(order, line, actor=actor, module=module, reason=reason)


def update_line(order, version, line_no, *, actor, module, expected_unit_minor=None, **changes):
    require_open_order(order, version, editable=True)
    line = get_line(order, line_no)
    if line.state == OrderLine.State.CANCELLED:
        raise Conflict("Строка уже отменена.")
    if line.state != OrderLine.State.DRAFT and (changes.keys() != {"guest_no"} or expected_unit_minor is not None):
        raise Conflict("У отправленной строки можно изменить только секцию гостя.")
    if changes.get("quantity") == 0:
        return remove_line(order, line, actor=actor, module=module)

    variant_id = changes.pop("variant_id", line.variant_id)
    modifiers = changes.pop("modifiers", None)
    snapshots = list(dal.line_modifiers(order.pk, line_no))
    changed_variant = variant_id != line.variant_id
    previous_selection = {mod.modifier_id: mod.quantity for mod in snapshots}
    changed_modifiers = modifiers is not None and (
        {mod["id"]: mod["quantity"] for mod in modifiers} != previous_selection
    )
    if "guest_no" in changes:
        active_guest(order.pk, changes["guest_no"])
    for field, value in changes.items():
        setattr(line, field, value)
    update_fields = list(changes)
    if changed_variant or changed_modifiers:
        variant, selected = selection_snapshots(variant_id, modifiers or [])
        if changed_variant:
            line.variant = variant
            line.item_name = variant.item.name
            line.variant_name = variant.name
            line.base_price_minor = variant.price_minor
            update_fields.extend(["variant", "item_name", "variant_name", "base_price_minor"])
        else:
            # Keep the stored unit price of options that remain selected.
            previous = {mod.modifier_id: mod for mod in snapshots}
            for modifier in selected:
                old = previous.get(modifier.modifier_id)
                if old is not None:
                    modifier.extra_minor = old.extra_minor
                    modifier.group_name = old.group_name
                    modifier.modifier_name = old.modifier_name
        snapshots = selected
    elif expected_unit_minor is not None:
        # Revalidate the unchanged selection under the menu lock without replacing its price snapshots.
        selection_snapshots(variant_id, [{"id": item.modifier_id, "quantity": item.quantity} for item in snapshots])

    check_expected_price(line, snapshots, expected_unit_minor)
    matching = matching_draft(line, snapshots) if line.state == OrderLine.State.DRAFT else None
    if matching is not None:
        increase_quantity(matching, line.quantity)
        cancel_lines(dal.order_lines(order.pk).filter(line_no=line_no), timezone.now())
        line = matching
    else:
        if update_fields:
            line.save(update_fields=update_fields)
        if changed_variant or changed_modifiers:
            dal.line_modifiers(order.pk, line_no).delete()
            insert_modifiers(line, snapshots)
    check_order_totals(order)
    advance(order)
    extra = {field: getattr(line, field) for field in ("line_no", "guest_no", "variant_id", "quantity",
                                                       "course_no", "comment", "state")}
    return order, extra, "line", line_no, "LINE_MERGED" if matching is not None else "LINE_UPDATED"


def replace_line(order, version, line_no, reason, **selection):
    require_open_order(order, version, editable=True)
    line = get_line(order, line_no)
    if line.batch_no is None or line.state == OrderLine.State.CANCELLED:
        raise Conflict("Заменить можно только действующую отправленную строку.")
    selection.setdefault("guest_no", line.guest_no)
    replacement = put_draft(order, **selection, merge=False)
    cancel_lines(dal.order_lines(order.pk).filter(line_no=line_no), timezone.now())
    check_order_totals(order)
    advance(order)
    return order, {"line_no": replacement.line_no}, "line", line_no, "LINE_REPLACED"


def cancel_order(order, version, reason=None, *, actor, module):
    require_open_order(order, version, editable=True)
    moment = timezone.now()
    cancel_open_order(order, moment, actor=actor, module=module, reason=reason)
    cancel_lines(dal.order_lines(order.pk).exclude(state=OrderLine.State.CANCELLED), moment)
    return order, {"state": order.state}, "order", order.pk, "ORDER_CANCELLED"


def set_discount(order, version, discount_bp, reason):
    require_open_order(order, version, editable=True)
    advance(order, discount_bp=discount_bp)
    return order, {"discount_bp": discount_bp}, "order", order.pk, "DISCOUNT_CHANGED"


def require_dine_in(order):
    if order.channel != SalesOrder.Channel.DINE_IN:
        raise Conflict("Операция доступна только для заказа в зале.")


def move_order(order, version, table_id):
    require_open_order(order, version, editable=True)
    require_dine_in(order)
    tables = {table.pk: table for table in dal.lock_tables([order.table_id, table_id])}
    target = tables.get(table_id)
    if target is None or target.archived_at is not None:
        raise NotFound("Стол не найден.")
    if SalesOrder.objects.filter(table_id=table_id, state=SalesOrder.State.OPEN).exists():
        raise Conflict("Стол уже занят.")
    advance(order, table_id=table_id)
    return order, {"table_id": table_id}, "order", order.pk, "ORDER_MOVED"


def change_responsible(order, version, responsible_id):
    require_open_order(order, version, editable=True)
    require_dine_in(order)
    responsible = active_waiter(responsible_id)
    advance(order, responsible_id=responsible.pk, responsible_name=responsible.display_name)
    extra = {"responsible_id": responsible.pk, "responsible_name": responsible.display_name}
    return order, extra, "order", order.pk, "RESPONSIBLE_CHANGED"


def send_batch(actor, order, version, line_nos):
    require_open_order(order, version, editable=True)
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


def release_course(order, version, course_no):
    require_open_order(order, version)
    lines = dal.order_lines(order.pk).filter(course_no=course_no, state=OrderLine.State.QUEUED,
                                             course_released_at__isnull=True)
    numbers = list(lines.values_list("line_no", flat=True))
    if not numbers:
        raise Conflict("Нет ожидающих строк этого курса.")
    lines.update(course_released_at=timezone.now())
    advance(order)
    return order, {"course_no": course_no, "line_nos": numbers}, "course", course_no, "COURSE_RELEASED"


def get_line(order, line_no):
    try:
        return dal.get_line(order.pk, line_no)
    except OrderLine.DoesNotExist as error:
        raise NotFound("Строка не найдена.") from error


def ready_batch(order, version, batch_no, line_nos):
    require_open_order(order, version)
    if not 1 <= batch_no <= INT_MAX:
        raise NotFound("Партия не найдена.")
    try:
        dal.get_batch(order.pk, batch_no)
    except KitchenBatch.DoesNotExist as error:
        raise NotFound("Партия не найдена.") from error
    eligible = dal.order_lines(order.pk).filter(
        batch_no=batch_no, state=OrderLine.State.QUEUED, course_released_at__isnull=False,
    )
    numbers = list(eligible.values_list("line_no", flat=True))
    if not numbers or numbers != line_nos:
        raise Conflict("Обновите состав доступных строк партии.")
    eligible.update(state=OrderLine.State.READY, ready_at=timezone.now())
    advance(order)
    return order, {"batch_no": batch_no, "line_nos": numbers}, "batch", batch_no, "BATCH_READY"


def change_line(order, version, line_no, target, expected):
    require_open_order(order, version)
    line = get_line(order, line_no)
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


def set_bill(order, version, *, request):
    require_open_order(order, version)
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


def close_order(actor, order, version, *, expected_total_minor, method, cash_minor, card_minor,
                cash_received_minor):
    require_open_order(order, version)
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
