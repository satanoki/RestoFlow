import json
from collections import Counter
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, connection, transaction

from ...models import (
    DiningTable,
    ItemModifier,
    ItemModifierGroup,
    MenuCategory,
    MenuItem,
    MenuVariant,
)
from ...order_queries import MONEY_MAX

SEED_DIR = Path(__file__).resolve().parents[4] / "seed_data"
INTEGER_MAX = 2**31 - 1
SMALLINT_MAX = 2**15 - 1


def read_document(path):
    with path.open(encoding="utf-8") as file:
        document = json.load(file)
    if not isinstance(document, dict):
        raise ValueError(f"{path.name}: expected a JSON object")
    return document


def read_fields(row, context, *, strings, integers, booleans=()):
    values = {}
    for field, limit in strings.items():
        value = row.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
            raise ValueError(f"{context}: invalid {field}")
        values[field] = value
    for field, (minimum, maximum) in integers.items():
        value = row.get(field)
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"{context}: invalid {field}")
        values[field] = value
    for field in booleans:
        value = row.get(field)
        if type(value) is not bool:
            raise ValueError(f"{context}: invalid {field}")
        values[field] = value
    return values


def read_rows(parent, field, context, *, key="name", strings, integers, booleans=()):
    rows = parent.get(field)
    if not isinstance(rows, list):
        raise ValueError(f"{context}: expected a list for {field}")
    keys = set()
    parsed = []
    for index, row in enumerate(rows):
        row_context = f"{context}.{field}[{index}]"
        if not isinstance(row, dict):
            raise ValueError(f"{row_context}: expected an object")
        values = read_fields(row, row_context, strings=strings, integers=integers, booleans=booleans)
        if values[key] in keys:
            raise ValueError(f"{row_context}: duplicate {key}")
        keys.add(values[key])
        parsed.append((values, row, row_context))
    return parsed


def read_menu(document):
    if (type(document.get("schema_version")) is not int or document["schema_version"] != 2
            or document.get("currency") != "RUB" or document.get("price_unit") != "kopeck"):
        raise ValueError("MENU_DATA.json: expected schema version 2 and RUB prices in kopecks")

    categories = read_rows(document, "categories", "menu", strings={"name": 100},
                           integers={"sort_order": (0, INTEGER_MAX)})
    for category, source_category, category_context in categories:
        category["items"] = []
        for item, source_item, item_context in read_rows(
            source_category, "items", category_context, strings={"name": 160}, integers={},
            booleans=("is_available",),
        ):
            category["items"].append(item)
            item["variants"] = []
            variants = read_rows(
                source_item, "variants", item_context, strings={"name": 100}, integers={"price_minor": (0, MONEY_MAX)},
                booleans=("is_available",),
            )
            if not variants or (len(variants) == 1 and variants[0][0]["name"] != "Стандартный"):
                raise ValueError(f"{item_context}: expected variants or one named Стандартный")
            if item["is_available"] and not any(variant["is_available"] for variant, _, _ in variants):
                raise ValueError(f"{item_context}: available item has no available variant")
            for variant, source_variant, variant_context in variants:
                item["variants"].append(variant)
                variant["modifier_groups"] = []
                for group, source_group, group_context in read_rows(
                    source_variant, "modifier_groups", variant_context, strings={"name": 100},
                    integers={"min_choices": (0, SMALLINT_MAX), "max_choices": (0, SMALLINT_MAX)},
                ):
                    variant["modifier_groups"].append(group)
                    options = read_rows(
                        source_group, "options", group_context, strings={"name": 100},
                        integers={"extra_minor": (0, MONEY_MAX), "max_quantity": (1, SMALLINT_MAX)},
                        booleans=("is_available",),
                    )
                    if not 0 <= group["min_choices"] <= group["max_choices"] <= len(options):
                        raise ValueError(f"{group_context}: invalid choice bounds")
                    group["options"] = [option for option, _, _ in options]
    return [category for category, _, _ in categories]


def read_tables(document):
    if (type(document.get("schema_version")) is not int or document["schema_version"] != 1
            or document.get("grid") != {"columns": 3, "rows": 7, "origin": "top_left", "index_base": 0}):
        raise ValueError("FLOOR_PLAN.json: expected schema version 1 and a zero-based 3×7 grid")
    rows = read_rows(document, "tables", "floor", key="label", strings={"label": 50},
                     integers={"grid_col": (0, 2), "grid_row": (0, 6)})
    tables = [table for table, _, _ in rows]
    if {table["label"] for table in tables} != {str(number) for number in range(1, 12)}:
        raise ValueError("FLOOR_PLAN.json: expected table labels 1 through 11")
    if len({(table["grid_col"], table["grid_row"]) for table in tables}) != len(tables):
        raise ValueError("FLOOR_PLAN.json: duplicate grid cell")
    return tables


def persist(model, key, values, counts):
    row, created = model.objects.get_or_create(defaults=values, **key)
    if not created and (row.archived_at is not None or any(getattr(row, field) != value for field, value in values.items())):
        identifier = key.get("name", key.get("label"))
        raise CommandError(f"Seed conflict in {model._meta.db_table} for {identifier!r} (id={row.pk})")
    counts[model._meta.db_table, "created" if created else "matched"] += 1
    return row


class Command(BaseCommand):
    help = "Import the RestoFlow demo catalog and floor plan into PostgreSQL."

    def add_arguments(self, parser):
        parser.add_argument("--data-dir", type=Path, default=SEED_DIR)

    def handle(self, *args, data_dir, **options):
        if connection.vendor != "postgresql":
            raise CommandError("The restaurant seed requires PostgreSQL.")
        try:
            categories = read_menu(read_document(data_dir / "MENU_DATA.json"))
            tables = read_tables(read_document(data_dir / "FLOOR_PLAN.json"))
        except (OSError, ValueError) as error:
            raise CommandError(str(error)) from error

        counts = Counter()
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    # Serialize imports in this database, including runs with different source directories.
                    cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", (0x52455354, 5))
                for category_data in categories:
                    category = persist(MenuCategory, {"name": category_data["name"]},
                                       {"sort_order": category_data["sort_order"]}, counts)
                    for item_data in category_data["items"]:
                        item = persist(MenuItem, {"category": category, "name": item_data["name"]},
                                       {"is_available": item_data["is_available"]}, counts)
                        for variant_data in item_data["variants"]:
                            variant = persist(MenuVariant, {"item": item, "name": variant_data["name"]},
                                              {"price_minor": variant_data["price_minor"],
                                               "is_available": variant_data["is_available"]}, counts)
                            for group_data in variant_data["modifier_groups"]:
                                group = persist(ItemModifierGroup, {"variant": variant, "name": group_data["name"]},
                                                {"min_choices": group_data["min_choices"],
                                                 "max_choices": group_data["max_choices"]}, counts)
                                for option in group_data["options"]:
                                    persist(ItemModifier, {"group": group, "name": option["name"]},
                                            {field: value for field, value in option.items() if field != "name"}, counts)
                for table in tables:
                    persist(DiningTable, {"label": table["label"]},
                            {"grid_col": table["grid_col"], "grid_row": table["grid_row"]}, counts)
        except IntegrityError as error:
            detail = getattr(error.__cause__, "diag", None)
            constraint = detail.constraint_name if detail else None
            raise CommandError(f"Seed constraint violation ({constraint or 'unknown constraint'})") from error

        for model in (MenuCategory, MenuItem, MenuVariant, ItemModifierGroup, ItemModifier, DiningTable):
            table = model._meta.db_table
            self.stdout.write(f"{table}: created={counts[table, 'created']} matched={counts[table, 'matched']}")
