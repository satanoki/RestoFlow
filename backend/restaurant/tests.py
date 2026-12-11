import json
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from psycopg.errors import LockNotAvailable

from . import dal
from .management.commands.seed_restaurant import SEED_DIR
from .models import (
    DiningTable,
    Employee,
    IdempotentCommand,
    ItemModifier,
    ItemModifierGroup,
    KitchenBatch,
    LineModifier,
    MenuCategory,
    MenuItem,
    MenuVariant,
    OrderGuest,
    OrderLine,
    Payment,
    SalesOrder,
)


class PostgreSQLSchemaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.employee = Employee.objects.create(username="test-waiter", display_name="Test", password="!",
                                               role=Employee.Role.WAITER, pin_lookup="a" * 64)
        cls.table = DiningTable.objects.create(label="1", grid_col=0, grid_row=0)
        cls.category = MenuCategory.objects.create(name="Test category", sort_order=0)
        cls.item = MenuItem.objects.create(category=cls.category, name="Test dish", is_available=True)
        cls.variant = MenuVariant.objects.create(item=cls.item, name="Test variant", price_minor=5000, is_available=True)
        cls.group = ItemModifierGroup.objects.create(variant=cls.variant, name="Test group", min_choices=0, max_choices=1)
        cls.modifier = ItemModifier.objects.create(group=cls.group, name="Test modifier", extra_minor=100,
                                                   is_available=True)
        cls.first = SalesOrder.objects.create(channel="TAKEAWAY", state="OPEN", created_by=cls.employee)
        cls.second = SalesOrder.objects.create(channel="TAKEAWAY", state="OPEN", created_by=cls.employee)
        OrderGuest.objects.create(order=cls.second, guest_no=2)
        KitchenBatch.objects.create(order=cls.second, batch_no=2, sent_by=cls.employee)

    def assert_rejected(self, constraint, write):
        with self.assertRaises(IntegrityError) as error, transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            write()
        self.assertEqual(error.exception.__cause__.diag.constraint_name, constraint)

    def make_line(self, order, line_no, **fields):
        values = {"state": "DRAFT", "variant": self.variant, "item_name": self.item.name,
                  "variant_name": self.variant.name, "base_price_minor": 5000, "quantity": 1}
        return OrderLine.objects.create(order=order, line_no=line_no, **(values | fields))

    def test_constraints_and_indexes_exist_in_postgresql(self):
        primary_keys = {
            "order_guest": ["order_id", "guest_no"],
            "order_line": ["order_id", "line_no"],
            "kitchen_batch": ["order_id", "batch_no"],
            "line_modifier": ["order_id", "line_no", "modifier_id"],
            "idempotent_command": ["actor_id", "operation", "request_key"],
            "payment": ["order_id"],
        }
        expected_indexes = {
            "sales_order": {
                "sales_order_one_open_per_table": ["table_id"],
                "sales_order_history_idx": ["state", "closed_at", "id"],
                "sales_order_responsible_idx": ["responsible_id", "state", "created_at"],
                "sales_order_cancelled_idx": ["cancelled_at"],
            },
            "order_line": {
                "order_line_queue_idx": ["order_id", "batch_no", "state"],
                "order_line_guest_idx": ["order_id", "guest_no"],
                "order_line_sales_idx": ["order_id", "state", "variant_id"],
                "order_line_variant_order_idx": ["variant_id", "order_id"],
                "order_line_cancelled_idx": ["cancelled_at"],
            },
            "kitchen_batch": {"kitchen_batch_queue_idx": ["sent_at", "order_id", "batch_no"]},
            "audit_event": {
                "audit_event_order_time_idx": ["order_id", "occurred_at"],
                "audit_event_actor_time_idx": ["actor_id", "occurred_at"],
            },
        }
        expected_fks = {
            "order_line_guest_fk": "FOREIGN KEY (order_id, guest_no) REFERENCES order_guest(order_id, guest_no)",
            "order_line_batch_fk": "FOREIGN KEY (order_id, batch_no) REFERENCES kitchen_batch(order_id, batch_no)",
            "line_modifier_line_fk": "FOREIGN KEY (order_id, line_no) REFERENCES order_line(order_id, line_no)",
        }
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database(), current_setting('server_version_num')::integer")
            database, version = cursor.fetchone()
            self.assertEqual(database, "restoflow_test")
            self.assertEqual(version // 10000, 16)
            for table, columns in primary_keys.items():
                with self.subTest(table=table):
                    constraints = connection.introspection.get_constraints(cursor, table)
                    self.assertEqual([entry["columns"] for entry in constraints.values() if entry["primary_key"]],
                                     [columns])
            for table, indexes in expected_indexes.items():
                constraints = connection.introspection.get_constraints(cursor, table)
                for name, columns in indexes.items():
                    with self.subTest(index=name):
                        self.assertTrue(constraints[name]["index"])
                        self.assertEqual(constraints[name]["columns"], columns)
            cursor.execute(
                "SELECT conname, pg_get_constraintdef(oid), convalidated FROM pg_constraint WHERE conname = ANY(%s)",
                [list(expected_fks)],
            )
            actual_fks = {name: (definition, validated) for name, definition, validated in cursor.fetchall()}
            for name, definition in expected_fks.items():
                self.assertEqual(actual_fks[name], (definition + " DEFERRABLE INITIALLY DEFERRED", True))
            for table, column, unique in (("employee", "pin_lookup", True), ("menu_variant", "item_id", False),
                                          ("django_session", "expire_date", False)):
                constraints = connection.introspection.get_constraints(cursor, table)
                self.assertTrue(any(entry["columns"] == [column] and (entry["unique"] if unique else entry["index"])
                                    for entry in constraints.values()))

    def test_composite_foreign_keys_for_guest_and_batch(self):
        self.make_line(self.first, 1)
        self.assert_rejected("order_line_guest_fk", lambda: self.make_line(self.first, 2, guest_no=2))
        self.assert_rejected("order_line_batch_fk", lambda: self.make_line(
            self.first, 2, batch_no=2, state="QUEUED", course_no=1,
        ))
        self.make_line(self.second, 2, guest_no=2, batch_no=2, state="QUEUED", course_no=1)
        self.assert_rejected("order_line_guest_fk", lambda: OrderGuest.objects.filter(
            order=self.second, guest_no=2,
        ).delete())

    def test_modifier_requires_line_of_same_order(self):
        self.make_line(self.first, 1)
        data = {"line_no": 1, "modifier": self.modifier, "group_name": self.group.name,
                "modifier_name": self.modifier.name, "extra_minor": 100, "quantity": 1}
        self.assert_rejected("line_modifier_line_fk", lambda: LineModifier.objects.create(order_id=self.second.pk, **data))
        modifier = LineModifier.objects.create(order_id=self.first.pk, **data)
        self.assertEqual(list(dal.line_modifiers(self.first.pk, 1)), [modifier])
        self.assertEqual(list(dal.line_modifiers(self.second.pk, 1)), [])

    def test_one_open_order_per_table_and_required_channel_fields(self):
        fields = {"channel": "DINE_IN", "table": self.table, "created_by": self.employee,
                  "responsible": self.employee, "responsible_name": self.employee.display_name}
        SalesOrder.objects.create(state="OPEN", **fields)
        self.assert_rejected("sales_order_one_open_per_table", lambda: SalesOrder.objects.create(state="OPEN", **fields))
        SalesOrder.objects.create(state="CLOSED", closed_at=timezone.now(), closed_total_minor=0, **fields)
        self.assert_rejected("sales_order_channel_fields", lambda: SalesOrder.objects.create(
            state="OPEN", **(fields | {"responsible": None}),
        ))
        self.assert_rejected("sales_order_state_fields", lambda: SalesOrder.objects.create(
            channel="TAKEAWAY", state="CLOSED", created_by=self.employee, closed_at=timezone.now(),
        ))

    def test_line_range_and_state_timestamps(self):
        self.assert_rejected("order_line_number_price_range", lambda: self.make_line(self.first, 1, quantity=0))
        self.assert_rejected("order_line_state_fields", lambda: self.make_line(self.first, 1, ready_at=timezone.now()))
        now = timezone.now()
        self.assert_rejected("order_line_timestamp_sequence", lambda: self.make_line(
            self.second, 1, batch_no=2, state="READY", course_released_at=now, ready_at=now - timedelta(seconds=1),
        ))
        self.make_line(self.first, 1, state="CANCELLED", cancelled_at=now)

    def test_payment_amount_methods_and_primary_key(self):
        order = SalesOrder.objects.create(channel="TAKEAWAY", state="CLOSED", created_by=self.employee,
                                          closed_at=timezone.now(), closed_total_minor=5000)
        fields = {"order": order, "amount_minor": 5000, "cash_minor": 2000, "card_minor": 3000,
                  "cash_received_minor": 2500, "received_by": self.employee, "method": "MIXED"}
        self.assert_rejected("payment_method_parts", lambda: Payment.objects.create(**(fields | {"method": "CASH"})))
        self.assert_rejected("payment_amounts_valid", lambda: Payment.objects.create(**(fields | {"amount_minor": 4999})))
        self.assert_rejected("payment_amounts_valid", lambda: Payment.objects.create(
            **(fields | {"amount_minor": 2**63 - 1, "cash_minor": 2**63 - 1, "cash_received_minor": 2**63 - 1}),
        ))
        Payment.objects.create(**fields)
        self.assert_rejected("payment_pkey", lambda: Payment.objects.create(**fields))

    def test_catalog_bounds_and_idempotency_status(self):
        self.assert_rejected("menu_variant_price_nonnegative", lambda: MenuVariant.objects.create(
            item=self.item, name="Invalid", price_minor=-1, is_available=True,
        ))
        self.assert_rejected("modifier_group_choice_range", lambda: ItemModifierGroup.objects.create(
            variant=self.variant, name="Invalid", min_choices=2, max_choices=1,
        ))
        self.assert_rejected("command_success_status", lambda: IdempotentCommand.objects.create(
            actor=self.employee, operation="open", request_key=uuid4(), request_hash="b" * 64,
            receipt={}, status_code=409,
        ))

    def test_dal_uses_complete_keys(self):
        guest = OrderGuest.objects.create(order=self.first, guest_no=2)
        batch = KitchenBatch.objects.create(order=self.first, batch_no=2, sent_by=self.employee)
        first_line = self.make_line(self.first, 2)
        self.make_line(self.second, 2)
        self.assertEqual(dal.get_guest(self.first.pk, 2), guest)
        self.assertEqual(dal.get_batch(self.first.pk, 2), batch)
        self.assertEqual(dal.get_line(self.first.pk, 2), first_line)
        key = uuid4()
        for operation, order in (("open", self.first), ("move", self.second)):
            IdempotentCommand.objects.create(actor=self.employee, operation=operation, request_key=key,
                                             request_hash="b" * 64, order=order, receipt={}, status_code=200)
        self.assertEqual(dal.get_receipt(self.employee.pk, "move", key).order_id, self.second.pk)


class PostgreSQLLockTests(TransactionTestCase):
    def test_dal_locks_rows_until_transaction_ends(self):
        employee = Employee.objects.create(username="lock-waiter", display_name="Test", password="!",
                                           role=Employee.Role.WAITER, pin_lookup="c" * 64)
        order = SalesOrder.objects.create(channel="TAKEAWAY", state="OPEN", created_by=employee)
        first = DiningTable.objects.create(label="1", grid_col=0, grid_row=0)
        second = DiningTable.objects.create(label="2", grid_col=1, grid_row=0)
        category = MenuCategory.objects.create(name="Test category", sort_order=0)
        item = MenuItem.objects.create(category=category, name="Test dish", is_available=True)
        queries = [
            ("SELECT id FROM sales_order WHERE id = %s FOR UPDATE NOWAIT", order.pk),
            ("SELECT id FROM dining_table WHERE id = %s FOR UPDATE NOWAIT", first.pk),
            ("SELECT id FROM dining_table WHERE id = %s FOR UPDATE NOWAIT", second.pk),
            ("SELECT id FROM menu_item WHERE id = %s FOR UPDATE NOWAIT", item.pk),
        ]
        with connection.Database.connect(**connection.get_connection_params()) as other, transaction.atomic():
            self.assertEqual(dal.lock_order(order.pk), order)
            self.assertEqual(dal.lock_tables([second.pk, first.pk]), [first, second])
            self.assertEqual(dal.lock_menu_items([item.pk]), [item])
            for query, pk in queries:
                with self.assertRaises(LockNotAvailable), other.transaction(), other.cursor() as cursor:
                    cursor.execute(query, [pk])
        with connection.Database.connect(**connection.get_connection_params()) as other, other.cursor() as cursor:
            for query, pk in queries:
                cursor.execute(query, [pk])
                self.assertEqual(cursor.fetchone(), (pk,))


class SeedTests(TestCase):
    def test_import_copies_catalog_and_floor_and_repeats_without_writes(self):
        call_command("seed_restaurant", stdout=StringIO())
        models = (MenuCategory, MenuItem, MenuVariant, ItemModifierGroup, ItemModifier, DiningTable)
        expected_counts = (21, 164, 186, 42, 140, 11)
        self.assertEqual(tuple(model.objects.count() for model in models), expected_counts)
        menu = json.loads((SEED_DIR / "MENU_DATA.json").read_text(encoding="utf-8"))
        with self.assertNumQueries(5):
            catalog = {category.name: category for category in dal.catalog()}
        for category_data in menu["categories"]:
            category = catalog[category_data["name"]]
            self.assertEqual(category.sort_order, category_data["sort_order"])
            items = {item.name: item for item in category.items.all()}
            for item_data in category_data["items"]:
                item = items[item_data["name"]]
                self.assertEqual(item.is_available, item_data["is_available"])
                variants = {variant.name: variant for variant in item.variants.all()}
                for variant_data in item_data["variants"]:
                    variant = variants[variant_data["name"]]
                    self.assertEqual(variant.price_minor, variant_data["price_minor"])
                    self.assertEqual(variant.is_available, variant_data["is_available"])
                    groups = {group.name: group for group in variant.modifier_groups.all()}
                    for group_data in variant_data["modifier_groups"]:
                        group = groups[group_data["name"]]
                        self.assertEqual((group.min_choices, group.max_choices),
                                         (group_data["min_choices"], group_data["max_choices"]))
                        options = {option.name: option for option in group.options.all()}
                        for option_data in group_data["options"]:
                            option = options[option_data["name"]]
                            self.assertEqual((option.extra_minor, option.max_quantity, option.is_available),
                                             (option_data["extra_minor"], option_data["max_quantity"],
                                              option_data["is_available"]))
        floor = json.loads((SEED_DIR / "FLOOR_PLAN.json").read_text(encoding="utf-8"))
        self.assertCountEqual(DiningTable.objects.values("label", "grid_col", "grid_row"), floor["tables"])
        before = {model: list(model.objects.order_by("pk").values()) for model in models}
        output = StringIO()
        call_command("seed_restaurant", stdout=output)
        for model, count in zip(models, expected_counts):
            self.assertEqual(list(model.objects.order_by("pk").values()), before[model])
            self.assertIn(f"{model._meta.db_table}: created=0 matched={count}", output.getvalue())

    def test_late_conflict_rolls_back_both_files(self):
        existing = DiningTable.objects.create(label="11", grid_col=1, grid_row=2)
        with self.assertRaisesMessage(CommandError, "Seed conflict in dining_table for '11'"):
            call_command("seed_restaurant", stdout=StringIO())
        for model in (MenuCategory, MenuItem, MenuVariant, ItemModifierGroup, ItemModifier):
            self.assertEqual(model.objects.count(), 0)
        self.assertEqual(list(DiningTable.objects.all()), [existing])
        existing.refresh_from_db()
        self.assertEqual((existing.grid_col, existing.grid_row), (1, 2))

    def test_rejects_non_integer_price_before_writing(self):
        menu = json.loads((SEED_DIR / "MENU_DATA.json").read_text(encoding="utf-8"))
        menu["categories"][0]["items"][0]["variants"][0]["price_minor"] = 1.5
        with TemporaryDirectory() as directory:
            (Path(directory) / "MENU_DATA.json").write_text(json.dumps(menu), encoding="utf-8")
            with self.assertRaisesMessage(CommandError, "invalid price_minor"):
                call_command("seed_restaurant", data_dir=Path(directory), stdout=StringIO())
        self.assertFalse(MenuCategory.objects.exists())
