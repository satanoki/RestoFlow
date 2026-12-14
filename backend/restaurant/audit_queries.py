from .history_queries import date_bounds
from .models import AuditEvent


ORDER_FIELDS = {
    "version", "state", "order_state", "table_id", "responsible_id", "responsible_name", "discount_bp",
    "guest_no", "line_no", "variant_id", "quantity", "course_no", "batch_no", "line_state", "total_minor",
    "change_minor", "bill_requested_at",
}
MENU_FIELDS = {
    "id", "name", "category_id", "item_id", "variant_id", "group_id", "price_minor", "extra_minor",
    "sort_order", "min_choices", "max_choices", "max_quantity", "is_available", "archived_at",
}
LINE_FIELDS = {"line_no", "guest_no", "variant_id", "quantity", "course_no", "state", "base_price_minor", "batch_no"}
EMPLOYEE_FIELDS = {"id", "display_name", "role", "is_active"}


def scalars(source, fields):
    return {key: value for key, value in source.items()
            if key in fields and (value is None or type(value) in (str, int, bool))}


def safe_state(subject, source):
    if not isinstance(source, dict):
        return None
    if subject == "employee":
        return scalars(source, EMPLOYEE_FIELDS)
    if subject in {"menu_category", "menu_item", "menu_variant", "item_modifier_group", "item_modifier"}:
        data = scalars(source, MENU_FIELDS)
        if isinstance(source.get("variant"), dict):
            data["variant"] = scalars(source["variant"], {"id", "name", "price_minor", "item_id", "is_available"})
        if isinstance(source.get("options"), list):
            fields = {"id", "name", "extra_minor", "max_quantity", "group_id", "is_available"}
            data["options"] = [scalars(option, fields) for option in source["options"] if isinstance(option, dict)]
        return data
    if subject not in {"order", "line", "batch", "course", "guest"}:
        return {}
    data = scalars(source, ORDER_FIELDS)
    if isinstance(source.get("line_nos"), list):
        data["line_nos"] = [number for number in source["line_nos"] if type(number) is int]
    for key in ("line", "result_line"):
        line = source.get(key)
        if isinstance(line, dict):
            data[key] = scalars(line, LINE_FIELDS)
            if isinstance(line.get("modifiers"), list):
                fields = {"modifier_id", "quantity", "extra_minor"}
                data[key]["modifiers"] = [scalars(mod, fields) for mod in line["modifiers"] if isinstance(mod, dict)]
    return data


def events(*, start=None, end=None, **filters):
    rows = (AuditEvent.objects.filter(**filters).select_related("actor").only(
        "id", "actor__display_name", "order_id", "action", "subject_type", "subject_ref",
        "occurred_at", "reason", "before_state", "after_state",
    ).order_by("-occurred_at", "-pk"))
    if start:
        lower, upper = date_bounds(start, end)
        rows = rows.filter(occurred_at__gte=lower, occurred_at__lt=upper)
    for row in rows:
        yield {
            "id": row.pk, "occurred_at": row.occurred_at, "actor_id": row.actor_id,
            "actor_name": row.actor.display_name, "order_id": row.order_id, "action": row.action,
            "subject_type": row.subject_type, "subject_ref": row.subject_ref,
            "reason": row.reason if row.subject_type in {"order", "line"} else None,
            "before_state": safe_state(row.subject_type, row.before_state),
            "after_state": safe_state(row.subject_type, row.after_state),
        }
