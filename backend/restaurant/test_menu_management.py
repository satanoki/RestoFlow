from unittest.mock import patch
from uuid import uuid4

from .models import (
    AuditEvent,
    IdempotentCommand,
    ItemModifier,
    ItemModifierGroup,
    LineModifier,
    MenuCategory,
    MenuItem,
    MenuVariant,
    OrderLine,
)
from .order_queries import MONEY_MAX
from .test_api import APIBase


class MenuTests(APIBase):
    def setUp(self):
        super().setUp()
        self.office = self.login("ADMIN", "Office")

    def change(self, kind, pk, data=None, status=200, client=None, key=None):
        client = client or self.office
        call = client.delete if data is None else client.put
        response = call(f"/api/menu/{kind}/{pk}/", data, format="json", secure=True,
                        HTTP_X_CSRFTOKEN=self.csrf(client), HTTP_REFERER="https://testserver/",
                        HTTP_IDEMPOTENCY_KEY=str(key or uuid4()))
        self.assertEqual(response.status_code, status, response.data)
        return response.json()

    def create(self, kind, data, status=201, **kwargs):
        return self.successful(self.office, f"/api/menu/{kind}/", data, status, **kwargs).get("id")

    def test_create_update_read_archive_tree(self):
        cat = self.create("categories", {"name": "Напитки", "sort_order": 3})
        self.change("categories", cat, {"name": "Чай", "sort_order": 1})
        first = {"name": "Малый", "price_minor": 50}
        dish = self.create("items", {"category_id": cat, "name": "Чай", "variant": first})
        self.change("categories", cat, status=409)
        self.change("items", dish, {"name": "Зелёный", "category_id": self.category.pk})
        self.change("categories", cat)
        variant = self.create("variants", {"item_id": dish, **dict(first, name="Большой")})
        self.change("variants", variant, dict(first, name="Средний", price_minor=75))
        group = self.create("groups", {"variant_id": variant, "name": "Сироп", "min_choices": 0, "max_choices": 2})
        fields = {"name": "Манго", "max_quantity": 2, "extra_minor": 25}
        option = self.create("modifiers", {"group_id": group, **fields})
        self.change("modifiers", option, dict(fields, extra_minor=40))
        self.change("groups", group, {"name": "Добавки", "min_choices": 1, "max_choices": 1})
        menu = self.get(self.office, "/api/menu/").json()
        item = next(i for i in menu[0]["items"] if i["id"] == dish)
        self.assertEqual(item["variants"][1]["modifier_groups"][0]["options"][0]["extra_minor"], 40)
        self.change("modifiers", option, status=400)
        self.change("groups", group, {"name": "Добавки", "min_choices": 0, "max_choices": 1})
        for kind, pk, model in (("modifiers", option, ItemModifier), ("groups", group, ItemModifierGroup),
                                ("variants", variant, MenuVariant), ("items", dish, MenuItem)):
            self.change(kind, pk)
            self.assertIsNotNone(model.objects.get(pk=pk).archived_at)
        self.assertEqual(len(self.get(self.office, "/api/menu/").json()[0]["items"]), 1)

    def test_invalid_configuration_rolls_back(self):
        self.change("variants", self.variant.pk, status=409)
        self.change("variants", self.variant.pk, {"name": "Размер", "price_minor": -1}, 400)
        self.change("modifiers", self.modifier.pk, {"name": "Сыр", "extra_minor": 1, "max_quantity": 0}, 400)
        self.create("items", {"category_id": self.category.pk, "name": "Без варианта"}, 400)
        fields = {"variant_id": self.variant.pk, "name": "Соус", "min_choices": 2, "max_choices": 2}
        option = {"name": "Карри", "max_quantity": 2, "extra_minor": 0}
        self.create("groups", dict(fields, max_choices=1), 400)
        self.create("groups", dict(fields, options=[option]), 400)
        self.create("groups", dict(fields, options=[option, option]), 409)
        self.assertFalse(AuditEvent.objects.exists())
        self.assertFalse(IdempotentCommand.objects.exists())
        self.create("groups", dict(fields, options=[option, dict(option, name="Томат")]))
        self.assertEqual(ItemModifier.objects.count(), 3)

    def test_conditional_menu_update_preserves_receipt_and_requires_all_fields(self):
        pk = self.variant.pk
        original = {"name": self.variant.name, "price_minor": self.variant.price_minor}
        data = {**original, "price_minor": 1600, "expected": original}
        self.change("variants", pk, dict(data, expected={"price_minor": 1000}), 400)
        key = uuid4()
        receipt = self.change("variants", pk, data, key=key)
        self.change("variants", pk, data, 409)
        self.assertEqual(self.change("variants", pk, data, key=key), receipt)
        self.change("variants", pk, dict(data, expected={**original, "price_minor": 1600}), 409, key=key)
        self.assertEqual(AuditEvent.objects.count(), 1)
        self.assertEqual(IdempotentCommand.objects.count(), 1)

    def test_office_scope_uuid_and_audit(self):
        path = "/api/menu/categories/"
        key = uuid4()
        data = {"name": "Новое", "sort_order": 1}
        pk = self.create("categories", data, key=key)
        self.assertEqual(self.create("categories", data, key=key), pk)
        self.create("categories", dict(data, name="Иное"), 409, key=key)
        self.create("categories", data, 409)
        for role, module in (("ADMIN", "Kitchen"), ("ADMIN", "POS"), ("COOK", "Kitchen"), ("WAITER", "Waiter")):
            client = self.login(role, module)
            self.successful(client, path, data, 403, key=key)
            self.change("categories", pk, data, 403, client)
            self.change("categories", pk, status=403, client=client)
        self.assertEqual(AuditEvent.objects.get().after_state["id"], pk)
        self.assertEqual(IdempotentCommand.objects.count(), 1)

    def test_audit_failure_rolls_back_creation(self):
        with (
            patch.object(AuditEvent.objects, "create", side_effect=RuntimeError("audit")),
            self.assertRaises(RuntimeError),
        ):
            self.create("categories", {"name": "Откат", "sort_order": 0})
        self.assertFalse(MenuCategory.objects.filter(name="Откат").exists())
        self.assertFalse(IdempotentCommand.objects.exists())

    def test_availability_permissions_independent_flags_and_replays(self):
        cook = self.login("COOK")
        admin = self.login("ADMIN", "Kitchen")
        waiter = self.login("WAITER")
        path = f"/api/menu/modifiers/{self.modifier.pk}/availability/"
        key = uuid4()
        stop = {"is_available": False}
        for client in (self.office, admin, self.office):
            self.assertEqual(self.successful(client, path, stop, key=key), {"id": self.modifier.pk})
        self.assertEqual(AuditEvent.objects.count(), 1)
        for client in (waiter, self.login("ADMIN", "POS"), self.login("WAITER", "POS")):
            self.successful(client, path, stop, 403, key=key)
        self.successful(admin, path, {"is_available": True}, 409, key=key)
        self.successful(cook, path, {"is_available": 1}, 400)
        for client in (cook, waiter):
            dish = self.get(client, "/api/menu/").json()[0]["items"][0]
            self.assertTrue(dish["is_available"])
            self.assertFalse(dish["is_orderable"])
            self.assertFalse(dish["variants"][0]["is_orderable"])
        for kind, pk in (("items", self.item.pk), ("variants", self.variant.pk)):
            self.successful(cook, f"/api/menu/{kind}/{pk}/availability/", stop)
        self.successful(cook, path, {"is_available": True})
        self.assertFalse(MenuItem.objects.get().is_available)
        self.assertFalse(MenuVariant.objects.get().is_available)
        self.assertTrue(ItemModifier.objects.get().is_available)

    def test_stop_send_and_history_after_catalog_edits(self):
        waiter = self.login("WAITER")
        cook = self.login("COOK")
        order = self.successful(waiter, "/api/orders/", {"table_id": self.table.pk}, 201)
        root = f"/api/orders/{order['order_id']}/"
        body = {"version": order["version"], "variant_id": self.variant.pk, "quantity": 1,
                "modifiers": [{"id": self.modifier.pk, "quantity": 1}]}
        line = self.successful(waiter, root + "lines/", body, 201)
        batch = {"version": line["version"], "line_nos": [line["line_no"]]}
        for kind, pk in (("items", self.item.pk), ("variants", self.variant.pk), ("modifiers", self.modifier.pk)):
            path = f"/api/menu/{kind}/{pk}/availability/"
            self.successful(cook, path, {"is_available": False})
            self.successful(waiter, root + "lines/", dict(body, version=line["version"]), 400)
            self.successful(waiter, root + "batches/", batch, 409)
            self.successful(cook, path, {"is_available": True})
        self.change("items", self.item.pk, {"category_id": self.category.pk, "name": "Новое"})
        self.change("variants", self.variant.pk, {"name": "Новый", "price_minor": 9000})
        self.change("groups", self.group.pk, {"name": "Новая", "min_choices": 1, "max_choices": 1})
        self.change("modifiers", self.modifier.pk, {"name": "Сыр", "extra_minor": 999, "max_quantity": 1})
        self.successful(waiter, root + "batches/", batch, 201)
        self.successful(cook, path, {"is_available": False})
        self.change("items", self.item.pk)
        self.assertEqual(self.get(waiter, "/api/menu/").json()[0]["items"], [])
        self.assertEqual(len(self.get(cook, "/api/kitchen/batches/").json()), 1)
        row, mod = OrderLine.objects.get(), LineModifier.objects.get()
        self.assertEqual((row.variant_id, row.item_name, row.variant_name, row.base_price_minor, row.state),
                         (self.variant.pk, self.item.name, self.variant.name, 1000, "QUEUED"))
        self.assertEqual((mod.modifier_id, mod.modifier_name, mod.group_name, mod.extra_minor),
                         (self.modifier.pk, self.modifier.name, self.group.name, 200))

    def test_stop_replay_after_parent_archive_is_rejected(self):
        cook = self.login("COOK")
        key = uuid4()
        path = f"/api/menu/modifiers/{self.modifier.pk}/availability/"
        payload = {"is_available": False}
        self.successful(cook, path, payload, key=key)
        archive_key = uuid4()
        self.change("items", self.item.pk, key=archive_key)
        self.change("items", self.item.pk, key=archive_key)
        self.successful(cook, path, payload, 409, key=key)
        self.assertEqual(AuditEvent.objects.count(), 2)

    def test_minimum_price_variant_update_and_exact_limit(self):
        fields = {"name": self.variant.name, "price_minor": MONEY_MAX}
        self.change("variants", self.variant.pk, fields, 400)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.price_minor, 1000)
        self.assertFalse(AuditEvent.objects.exists())
        self.assertFalse(IdempotentCommand.objects.exists())
        self.change("variants", self.variant.pk, dict(fields, price_minor=MONEY_MAX - 200))
        self.assertTrue(self.get(self.office, "/api/menu/").json()[0]["items"][0]["is_orderable"])
        waiter = self.login("WAITER")
        order = self.successful(waiter, "/api/orders/", {"table_id": self.table.pk}, 201)
        path = f"/api/orders/{order['order_id']}/lines/"
        body = {"version": order["version"], "variant_id": self.variant.pk, "quantity": 1}
        for quantity, code in [(2, 400), (1, 201)]:
            self.successful(waiter, path, dict(body, modifiers=[{"id": self.modifier.pk, "quantity": quantity}]), code)

    def test_minimum_price_optional_and_required_group_creation(self):
        variant = self.create("variants", {"item_id": self.item.pk, "name": "Предел", "price_minor": MONEY_MAX})
        option = {"name": "Соус", "extra_minor": 1, "max_quantity": 2}
        group = {"variant_id": variant, "name": "Добавки", "min_choices": 1, "max_choices": 1, "options": [option]}
        self.create("groups", group, 400)
        self.assertFalse(ItemModifierGroup.objects.filter(variant_id=variant).exists())
        pk = self.create("groups", dict(group, min_choices=0))
        self.change("groups", pk, {"name": "Добавки", "min_choices": 1, "max_choices": 1}, 400)
        self.assertEqual(ItemModifierGroup.objects.get(pk=pk).min_choices, 0)
        self.assertTrue(self.get(self.office, "/api/menu/").json()[0]["items"][0]["variants"][1]["is_orderable"])

    def test_minimum_price_distinct_choices_across_groups_and_archive(self):
        self.change("variants", self.variant.pk, {"name": self.variant.name, "price_minor": MONEY_MAX - 205})
        self.create("modifiers", {"group_id": self.group.pk, "name": "Дорогой", "extra_minor": 201, "max_quantity": 1})
        options = [{"name": str(cost), "extra_minor": cost, "max_quantity": 3} for cost in (9, 3, 2)]
        pk = self.create("groups", {"variant_id": self.variant.pk, "name": "Соусы", "min_choices": 2,
                                    "max_choices": 3, "options": options})
        cheap = ItemModifier.objects.get(group_id=pk, extra_minor=2)
        self.change("modifiers", cheap.pk, {"name": cheap.name, "extra_minor": 4, "max_quantity": 3}, 400)
        self.change("modifiers", self.modifier.pk, status=400)
        self.assertTrue(ItemModifier.objects.filter(pk=self.modifier.pk, archived_at=None).exists())
        cheap.refresh_from_db()
        self.assertEqual(cheap.extra_minor, 2)
        self.change("groups", pk)
        self.change("modifiers", self.modifier.pk)

    def test_minimum_price_stop_and_restore_without_kitchen_finance(self):
        self.change("variants", self.variant.pk, {"name": self.variant.name, "price_minor": MONEY_MAX - 200})
        self.create("modifiers", {"group_id": self.group.pk, "name": "Дорогой", "extra_minor": 201, "max_quantity": 1})
        cook = self.login("COOK")
        path = f"/api/menu/modifiers/{self.modifier.pk}/availability/"
        for available in (False, True):
            self.assertEqual(self.successful(cook, path, {"is_available": available}), {"id": self.modifier.pk})
            dish = self.get(cook, "/api/menu/").json()[0]["items"][0]
            self.assertTrue(dish["is_available"])
            self.assertEqual(dish["is_orderable"], available)
            self.assertEqual(dish["variants"][0]["is_orderable"], available)
            self.assertNotIn("minor", str(dish))

    def test_minimum_price_existing_overflow_and_zero_cost_alternative(self):
        # A configuration saved before B-01 may already exceed the monetary range.
        MenuVariant.objects.filter(pk=self.variant.pk).update(price_minor=MONEY_MAX)
        dish = self.get(self.office, "/api/menu/").json()[0]["items"][0]
        self.assertFalse(dish["is_orderable"])
        self.assertFalse(dish["variants"][0]["is_orderable"])
        self.create("variants", {"item_id": self.item.pk, "name": "Малый", "price_minor": 500})
        dish = self.get(self.office, "/api/menu/").json()[0]["items"][0]
        self.assertTrue(dish["is_orderable"])
        self.assertFalse(dish["variants"][0]["is_orderable"])
        self.create("modifiers", {"group_id": self.group.pk, "name": "Без доплаты", "extra_minor": 0,
                                  "max_quantity": 1})
        dish = self.get(self.office, "/api/menu/").json()[0]["items"][0]
        self.assertTrue(dish["variants"][0]["is_orderable"])
