from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from . import dal
from .access import require_current_access
from .api_errors import Conflict
from .models import ItemModifier, ItemModifierGroup, MenuCategory, MenuItem, MenuVariant
from .order_queries import BIGINT_MAX, checked_minor
from .order_service import begin_command, record_command, require_expected_fields


# Parent links below the dish are immutable. Resolve the dish first, then
# re-read the full path after acquiring the same lock as add/send.
ITEM_PATH = {MenuItem: "pk", MenuVariant: "item_id", ItemModifierGroup: "variant__item_id",
             ItemModifier: "group__variant__item_id"}
PARENT = {MenuItem: "category", MenuVariant: "item", ItemModifierGroup: "variant", ItemModifier: "group"}


def active_object(model, pk):
    if pk < 1 or pk > BIGINT_MAX:
        raise NotFound("Объект меню не найден.")
    rows = model.objects.filter(pk=pk)
    try:
        if model is MenuCategory:
            obj = rows.select_for_update().get()
        else:
            item_id = rows.values_list(ITEM_PATH[model], flat=True).get()
            dal.lock_menu_items([item_id])
            obj = rows.get()
    except model.DoesNotExist as error:
        raise NotFound("Объект меню не найден.") from error
    node = obj
    while node is not None:
        if node.archived_at:
            raise Conflict("Объект меню находится в архиве.")
        parent = PARENT.get(type(node))
        node = getattr(node, parent) if parent else None
    return obj


def snapshot(obj):
    return {f.attname: getattr(obj, f.attname) for f in obj._meta.fields if f.name != "archived_at"}


def create_entry(model, fields):
    if model in PARENT:
        link = PARENT[model]
        active_object(model._meta.get_field(link).related_model, fields[link + "_id"])
    if model in ITEM_PATH and model is not ItemModifierGroup:
        fields["is_available"] = True
    variant = fields.pop("variant", None)
    options = fields.pop("options", [])
    obj = model.objects.create(**fields)
    after = snapshot(obj)
    if variant:
        after["variant"] = snapshot(MenuVariant.objects.create(item=obj, is_available=True, **variant))
    if model is ItemModifierGroup:
        after["options"] = [snapshot(ItemModifier.objects.create(group=obj, is_available=True, **option))
                            for option in options]
    return obj, after


def check_minimum_price(variant, *, available_only):
    total = variant.price_minor
    for group in variant.modifier_groups.all():
        if group.archived_at or not group.min_choices:
            continue
        # The minimum counts distinct options, each selected once regardless of max_quantity.
        prices = sorted(option.extra_minor for option in group.options.all()
                        if not option.archived_at and (not available_only or option.is_available))
        if len(prices) < group.min_choices:
            raise ValidationError("Недостаточно модификаторов для обязательного выбора.")
        total += sum(prices[:group.min_choices])
    checked_minor(total)


def check_configuration(obj):
    if isinstance(obj, MenuVariant):
        if obj.archived_at:
            return
        variant_id = obj.pk
    elif isinstance(obj, ItemModifierGroup):
        variant_id = obj.variant_id
    elif isinstance(obj, ItemModifier):
        variant_id = obj.group.variant_id
    else:
        return
    check_minimum_price(dal.get_variant(variant_id), available_only=False)


def can_order(variant):
    if not variant.is_available:
        return False
    try:
        check_minimum_price(variant, available_only=True)
    except ValidationError:
        return False
    return True


def archive(obj):
    if isinstance(obj, MenuCategory) and obj.items.filter(archived_at=None).exists():
        raise Conflict("Сначала перенесите или архивируйте активные блюда.")
    if isinstance(obj, MenuVariant) and not obj.item.variants.filter(archived_at=None).exclude(pk=obj.pk).exists():
        raise Conflict("Нельзя архивировать последний вариант активного блюда.")
    obj.archived_at = timezone.now()
    obj.save(update_fields=["archived_at"])
    return {"archived_at": obj.archived_at.isoformat()}


@transaction.atomic
def execute(actor, model, method, key, pk, payload):
    kind = model._meta.db_table
    operation = f"{kind}_{method}"
    command, digest = begin_command(actor, operation, key, {"id": pk}, payload)
    if command:
        if command.request_hash != digest:
            raise Conflict("Этот UUID уже использован для другого запроса.")
        # Kitchen can manage stops only within the current, non-archived catalog.
        if method == "availability":
            active_object(model, pk)
        require_current_access(actor)
        return command.status_code, command.receipt

    before = None
    fields = payload.copy()
    expected = fields.pop("expected", None)
    try:
        if method == "create":
            obj, after = create_entry(model, fields)
        else:
            if model is MenuItem and method == "update":
                active_object(MenuCategory, payload["category_id"])
            obj = active_object(model, pk)
            before = snapshot(obj)
            require_expected_fields(before, expected)
            if method == "archive":
                after = archive(obj)
            else:
                for field, value in fields.items():
                    setattr(obj, field, value)
                obj.save(update_fields=list(fields))
                after = snapshot(obj)
        # Temporary stops affect ordering only. They must never prevent stopping an option.
        if method != "availability":
            check_configuration(obj)
    except IntegrityError as error:
        if getattr(error.__cause__, "sqlstate", None) == "23505":
            raise Conflict("Название уже используется в этом разделе меню.") from error
        raise
    return record_command(actor, operation, key, digest, 201 if method == "create" else 200,
                          {"id": obj.pk}, action_name=operation.upper(), subject_type=kind,
                          subject=obj.pk, before=before, after=after)


def catalog():
    categories = list(dal.catalog())
    for category in categories:
        for item in category.items.all():
            item.is_orderable = False
            for variant in item.variants.all():
                variant.is_orderable = item.is_available and can_order(variant)
                if variant.is_orderable:
                    item.is_orderable = True
    return categories
