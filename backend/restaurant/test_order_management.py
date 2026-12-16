from unittest.mock import patch
from uuid import uuid4

from django.utils import timezone

from .models import (
    AuditEvent,
    DiningTable,
    Employee,
    IdempotentCommand,
    ItemModifier,
    KitchenBatch,
    LineModifier,
    MenuVariant,
    OrderGuest,
    OrderLine,
    SalesOrder,
)
from .order_queries import MONEY_MAX
from .test_api import APIBase


class OrderManagementTests(APIBase):
    def setUp(self):
        super().setUp()
        self.pos = self.login("WAITER", "POS")

    def open(self, **fields):
        opened = self.successful(self.pos, "/api/orders/", fields or {"table_id": self.table.pk}, status=201)
        return f"/api/orders/{opened['order_id']}/", opened

    def selection(self, version, **fields):
        return {"version": version, "variant_id": self.variant.pk, "quantity": 1,
                "modifiers": [{"id": self.modifier.pk, "quantity": 1}], **fields}

    def draft(self, root, version, **fields):
        return self.successful(self.pos, root + "lines/", self.selection(version, **fields), status=201)

    def send(self, root, line):
        return self.successful(self.pos, root + "batches/", {
            "version": line["version"], "line_nos": [line["line_no"]],
        }, status=201)

    def write(self, method, path, body=None, *, status=200, client=None, key=None):
        client = client or self.pos
        response = getattr(client, method)(
            path, body, format="json", secure=True, HTTP_X_CSRFTOKEN=self.csrf(client),
            HTTP_REFERER="https://testserver/", HTTP_IDEMPOTENCY_KEY=str(key or uuid4()),
        )
        self.assertEqual(response.status_code, status, response.data)
        return response.json()

    def test_takeaway_pos_and_idempotent_replays_still_check_channel(self):
        body = {"channel": "TAKEAWAY"}
        mobile = self.login("WAITER", "Waiter")
        key = uuid4()
        self.assertEqual(self.post(mobile, "/api/orders/", body, key=key).status_code, 403)
        self.assertEqual(self.post(self.pos, "/api/orders/", body | {"table_id": self.table.pk}).status_code, 400)
        opened = self.successful(self.pos, "/api/orders/", body, status=201, key=key)
        self.assertEqual(self.successful(self.pos, "/api/orders/", body, status=201, key=key), opened)
        self.assertEqual(self.post(mobile, "/api/orders/", body, key=key).status_code, 404)
        order = SalesOrder.objects.get(pk=opened["order_id"])
        self.assertEqual((order.created_by_id, order.table_id, order.responsible_id), (self.waiter.pk, None, None))
        self.assertEqual(list(OrderGuest.objects.filter(order=order).values_list("guest_no", flat=True)), [1])
        root = f"/api/orders/{order.pk}/"
        line_key = uuid4()
        command = self.selection(1)
        self.successful(self.pos, root + "lines/", command, status=201, key=line_key)
        self.assertEqual(self.post(mobile, root + "lines/", command, key=line_key).status_code, 404)
        self.assertEqual(self.get(mobile, root).status_code, 404)
        self.assertEqual(self.get(mobile, "/api/orders/").json(), [])
        self.assertEqual(self.get(mobile, "/api/orders/?channel=TAKEAWAY").status_code, 403)
        self.assertEqual(self.get(self.pos, "/api/orders/?channel=TAKEAWAY").json()[0]["id"], order.pk)
        self.assertEqual(self.get(self.pos, "/api/orders/?channel=DINE_IN").json(), [])
        self.assertEqual(self.get(self.pos, "/api/floor/").json()[0]["status"], "FREE")
        self.assertEqual(IdempotentCommand.objects.filter(order=order).count(), 2)

    def test_replay_checks_current_order_scope_after_colleague_cancels(self):
        root, opened = self.open()
        colleague = Employee.objects.create(username="colleague", display_name="Другой", role="WAITER",
                                            pin_lookup="a" * 64, password="!")
        # A session for a colleague is sufficient here. The PIN flow is tested separately.
        self.pos.force_login(colleague, backend="restaurant.access.PinBackend")
        session = self.pos.session
        session.update({"auth_version": colleague.auth_version, "work_module": "POS"})
        session.save()
        key = uuid4()
        command = self.selection(opened["version"])
        line = self.successful(self.pos, root + "lines/", command, status=201, key=key)
        admin = self.login("ADMIN")
        self.successful(admin, root + "cancel/", {"version": line["version"]})
        self.assertEqual(self.post(self.pos, root + "lines/", command, key=key).status_code, 404)
        owner = self.login("WAITER", "POS")
        self.assertEqual(self.get(owner, root).json()["state"], "CANCELLED")
        self.assertEqual(IdempotentCommand.objects.filter(order_id=opened["order_id"]).count(), 3)

    def test_guest_moves_merge_distinct_snapshots_and_preserve_numbering(self):
        root, opened = self.open()
        self.write("delete", root + "guests/1/?version=1", status=409)
        second = self.successful(self.pos, root + "guests/", {"version": 1}, status=201)
        self.assertEqual(second["guest_no"], 2)
        self.write("delete", root + "guests/2/?version=2")
        third = self.successful(self.pos, root + "guests/", {"version": 3}, status=201)
        self.assertEqual(third["guest_no"], 3)
        old = self.draft(root, third["version"], guest_no=3)
        new = self.draft(root, old["version"], guest_no=None, comment="Отдельно")
        changed = self.write("patch", root + "lines/2/", {
            "version": new["version"], "guest_no": 3, "comment": "", "quantity": 2,
        })
        self.assertEqual((changed["line_no"], changed["quantity"]), (1, 3))
        MenuVariant.objects.filter(pk=self.variant.pk).update(price_minor=1500)
        ItemModifier.objects.filter(pk=self.modifier.pk).update(extra_minor=300)
        new_price = self.draft(root, changed["version"], guest_no=3)
        self.assertEqual(new_price["line_no"], 3)
        self.write("delete", root + f"guests/3/?version={new_price['version']}", status=409)
        moved = self.write("patch", root + "lines/1/", {
            "version": new_price["version"], "guest_no": None, "course_no": 2, "comment": "Общий",
        })
        details = self.get(self.pos, root).json()
        self.assertEqual(details["sections"], [{"guest_no": 1, "subtotal_minor": 0},
                                               {"guest_no": 3, "subtotal_minor": 1800},
                                               {"guest_no": None, "subtotal_minor": 3600}])
        self.assertEqual(details["total_minor"], 5400)
        self.assertEqual(details["lines"][0]["base_price_minor"], 1000)
        self.assertEqual(details["lines"][0]["modifiers"][0]["extra_minor"], 200)
        self.assertEqual(details["lines"][1]["state"], "CANCELLED")
        self.write("delete", root + f"lines/3/?version={moved['version']}")
        next_line = self.draft(root, moved["version"] + 1)
        self.assertEqual(next_line["line_no"], 4)
        self.assertEqual(OrderLine.objects.filter(order_id=opened["order_id"]).count(), 4)

    def test_modifier_quantity_and_course_keep_drafts_distinct(self):
        root, _ = self.open()
        first = self.draft(root, 1)
        second = self.draft(root, first["version"], modifiers=[{"id": self.modifier.pk, "quantity": 2}])
        third = self.draft(root, second["version"], course_no=1)
        self.assertEqual([first["line_no"], second["line_no"], third["line_no"]], [1, 2, 3])
        ItemModifier.objects.filter(pk=self.modifier.pk).update(extra_minor=500)
        merged = self.write("patch", root + "lines/2/", {
            "version": third["version"], "modifiers": [{"id": self.modifier.pk, "quantity": 1}],
        })
        self.assertEqual((merged["line_no"], merged["quantity"]), (1, 2))
        self.assertEqual(self.get(self.pos, root).json()["total_minor"], 3600)

    def test_zero_quantity_cancels_last_line_and_releases_table(self):
        root, opened = self.open()
        line = self.draft(root, 1)
        removed = self.write("patch", root + "lines/1/", {"version": line["version"], "quantity": 0})
        self.assertEqual((removed["state"], removed["order_state"]), ("CANCELLED", "CANCELLED"))
        row = OrderLine.objects.get(order_id=opened["order_id"], line_no=1)
        self.assertEqual((row.quantity, row.state), (1, "CANCELLED"))
        self.assertEqual(self.get(self.pos, "/api/floor/").json()[0]["status"], "FREE")
        self.assertEqual(self.post(self.pos, root + "guests/", {"version": removed["version"]}).status_code, 409)

    def test_sent_line_replacement_precheck_authorization_and_rollback(self):
        root, opened = self.open()
        batch = self.send(root, self.draft(root, 1))
        admin = self.login("ADMIN")
        bill = self.successful(self.pos, root + "bill/", {"version": batch["version"]})
        replace = root + "lines/1/replace/"
        command = self.selection(bill["version"], reason="Исправление")
        self.assertEqual(self.post(admin, replace, command).status_code, 409)
        self.write("patch", root + "lines/1/", {"version": bill["version"], "guest_no": None}, status=409)
        ready = self.successful(self.pos, root + "bill/cancel/", {"version": bill["version"]})
        command["version"] = ready["version"]
        self.assertEqual(self.post(self.pos, replace, command).status_code, 403)
        self.assertEqual(self.post(admin, replace, command | {"reason": " "}).status_code, 400)
        self.assertEqual(self.post(admin, replace, command | {"modifiers": []}).status_code, 400)
        self.write("patch", root + "lines/1/", {"version": ready["version"], "quantity": 2}, status=409)
        self.write("delete", root + f"lines/1/?version={ready['version']}", status=409)
        sent = OrderLine.objects.get(order_id=opened["order_id"], line_no=1)
        self.assertEqual(sent.state, "QUEUED")

        key = uuid4()
        with (
            patch.object(IdempotentCommand.objects, "create", side_effect=RuntimeError("test rollback")),
            self.assertRaises(RuntimeError),
        ):
            self.post(admin, replace, command, key=key)
        sent.refresh_from_db()
        self.assertEqual(sent.state, "QUEUED")
        self.assertFalse(OrderLine.objects.filter(order_id=sent.order_id, line_no=2).exists())
        self.assertFalse(AuditEvent.objects.filter(action="LINE_REPLACED").exists())
        replacement = self.successful(admin, replace, command, status=201, key=key)
        self.assertEqual(self.successful(admin, replace, command, status=201, key=key), replacement)
        sent.refresh_from_db()
        self.assertEqual((sent.state, sent.batch_no), ("CANCELLED", 1))
        self.assertEqual(LineModifier.objects.get(order_id=sent.order_id, line_no=1).extra_minor, 200)
        event = AuditEvent.objects.get(action="LINE_REPLACED")
        self.assertEqual((event.reason, event.before_state["line"]["state"], event.after_state["line_no"]),
                         ("Исправление", "QUEUED", replacement["line_no"]))
        self.assertEqual(KitchenBatch.objects.filter(order_id=sent.order_id).count(), 1)

    def test_sent_cancellation_requires_pos_admin_and_preserves_history(self):
        root, opened = self.open()
        batch = self.send(root, self.draft(root, 1))
        admin = self.login("ADMIN")
        office = self.login("ADMIN", "Office")
        delete = root + "lines/1/cancel/"
        body = {"version": batch["version"], "reason": "Гость отказался"}
        for path in (delete, root + "cancel/"):
            self.assertEqual(self.post(self.pos, path, body).status_code, 403)
            self.assertEqual(self.post(office, path, body).status_code, 403)
            self.assertEqual(self.post(admin, path, {"version": batch["version"]}).status_code, 400)
        result = self.successful(admin, delete, body)
        self.assertEqual(result["order_state"], "CANCELLED")
        line = OrderLine.objects.get(order_id=opened["order_id"], line_no=1)
        self.assertEqual((line.state, line.batch_no), ("CANCELLED", batch["batch_no"]))
        next_root, _ = self.open()
        next_batch = self.send(next_root, self.draft(next_root, 1))
        cancelled = self.successful(admin, next_root + "cancel/", body | {"version": next_batch["version"]})
        self.assertEqual(cancelled["state"], "CANCELLED")
        self.assertEqual(self.get(self.pos, next_root + "sale/").status_code, 404)

    def assert_last_draft_after_send_requires_order_cancellation(self, method):
        root, opened = self.open()
        order_id = opened["order_id"]
        batch = self.send(root, self.draft(root, opened["version"]))
        draft = self.draft(root, batch["version"])
        extra = self.draft(root, draft["version"], comment="Отдельный черновик")
        admin = self.login("ADMIN", "POS")
        sent_cancelled = self.successful(admin, root + "lines/1/cancel/", {
            "version": extra["version"], "reason": "Отмена отправленной позиции",
        })

        def remove(client, line, version, status):
            path = root + f"lines/{line['line_no']}/"
            if method == "delete":
                return self.write(method, path + f"?version={version}", client=client, status=status)
            return self.write(method, path, {"version": version, "quantity": 0}, client=client, status=status)

        removed = remove(self.pos, extra, sent_cancelled["version"], 200)
        self.assertEqual(removed["order_state"], "OPEN")
        version = removed["version"]

        def snapshot():
            return (
                SalesOrder.objects.filter(pk=order_id).values().get(),
                list(OrderLine.objects.filter(order_id=order_id).order_by("line_no").values()),
                list(AuditEvent.objects.filter(order_id=order_id).order_by("pk").values()),
                IdempotentCommand.objects.filter(order_id=order_id).count(),
            )

        unchanged = snapshot()
        remove(self.pos, draft, version, 403)
        self.assertEqual(snapshot(), unchanged)
        remove(admin, draft, version, 400)
        self.assertEqual(snapshot(), unchanged)

        reason = "Отмена оставшегося заказа"
        result = self.successful(admin, root + "cancel/", {"version": version, "reason": reason})
        self.assertEqual((result["state"], result["version"]), ("CANCELLED", version + 1))
        self.assertFalse(OrderLine.objects.filter(order_id=order_id).exclude(state="CANCELLED").exists())
        event = AuditEvent.objects.get(order_id=order_id, action="ORDER_CANCELLED")
        self.assertEqual(event.reason, reason)
        self.assertEqual(self.get(self.pos, "/api/floor/").json()[0]["status"], "FREE")

    def test_delete_last_draft_cannot_cancel_previously_sent_order(self):
        self.assert_last_draft_after_send_requires_order_cancellation("delete")

    def test_zero_quantity_cannot_cancel_previously_sent_order(self):
        self.assert_last_draft_after_send_requires_order_cancellation("patch")

    def test_discount_move_and_owner_keep_batch_and_require_cancelled_precheck(self):
        root, opened = self.open()
        guest = self.successful(self.pos, root + "guests/", {"version": 1}, status=201)
        batch = self.send(root, self.draft(root, guest["version"], guest_no=guest["guest_no"]))
        order_id = opened["order_id"]
        sent_at = KitchenBatch.objects.get(order_id=order_id).sent_at
        admin = self.login("ADMIN")
        kitchen = self.login("COOK")
        target = DiningTable.objects.create(label="2", grid_col=1, grid_row=0)
        occupied = DiningTable.objects.create(label="3", grid_col=2, grid_row=0)
        self.open(table_id=occupied.pk)
        colleague = Employee.objects.create(username="new-owner", display_name="Новый", role="WAITER",
                                            pin_lookup="b" * 64, password="!")
        bill = self.successful(self.pos, root + "bill/", {"version": batch["version"]})
        operations = {"discount/": {"discount_bp": 1250, "reason": "Скидка"},
                      "move/": {"table_id": target.pk}, "responsible/": {"responsible_id": colleague.pk}}
        for path, data in operations.items():
            self.assertEqual(self.post(admin, root + path, data | {"version": bill["version"]}).status_code, 409)
        current = self.successful(self.pos, root + "bill/cancel/", {"version": bill["version"]})
        self.assertEqual(self.post(self.pos, root + "discount/",
                                  operations["discount/"] | {"version": current["version"]}).status_code, 403)
        discount = self.successful(admin, root + "discount/", operations["discount/"] | current_version(current))
        self.assertEqual(self.post(self.pos, root + "move/",
                                  {"version": discount["version"], "table_id": occupied.pk}).status_code, 409)
        target.archived_at = timezone.now()
        target.save(update_fields=["archived_at"])
        self.assertEqual(self.post(self.pos, root + "move/",
                                  operations["move/"] | current_version(discount)).status_code, 404)
        target.archived_at = None
        target.save(update_fields=["archived_at"])
        moved = self.successful(self.pos, root + "move/", operations["move/"] | current_version(discount))
        details = self.get(self.pos, root).json()
        self.assertEqual((details["table_id"], details["guests"], details["discount_bp"], details["total_minor"],
                          details["responsible_id"]), (target.pk, [1, 2], 1250, 1050, self.waiter.pk))
        line = details["lines"][0]
        self.assertEqual((line["guest_no"], line["batch_no"], line["state"]), (2, batch["batch_no"], "QUEUED"))
        moved_line = self.write("patch", root + "lines/1/", {"version": moved["version"], "guest_no": None})
        owner = self.successful(admin, root + "responsible/",
                                operations["responsible/"] | current_version(moved_line))
        self.assertEqual(owner["responsible_id"], colleague.pk)
        self.assertEqual(list(KitchenBatch.objects.filter(order_id=order_id).values_list("sent_at", flat=True)),
                         [sent_at])
        card = self.get(kitchen, "/api/kitchen/batches/").json()[0]
        self.assertEqual((card["table_label"], card["responsible_name"]), ("2", colleague.display_name))
        self.assertIsNone(self.get(self.pos, root).json()["lines"][0]["guest_no"])
        event = AuditEvent.objects.get(action="RESPONSIBLE_CHANGED")
        self.assertEqual(event.before_state["responsible_id"], self.waiter.pk)
        self.assertEqual(event.after_state["responsible_id"], colleague.pk)
        self.assertEqual(self.get(self.pos, "/api/floor/").json()[0]["status"], "FREE")

    def test_edit_overflow_rolls_back_without_receipt(self):
        root, opened = self.open()
        MenuVariant.objects.filter(pk=self.variant.pk).update(price_minor=MONEY_MAX - 200)
        draft = self.draft(root, 1)
        self.write("patch", root + "lines/1/", {"version": draft["version"], "quantity": 2}, status=400)
        order = SalesOrder.objects.get(pk=opened["order_id"])
        self.assertEqual(order.version, draft["version"])
        self.assertEqual(OrderLine.objects.get(order=order).quantity, 1)
        self.assertFalse(IdempotentCommand.objects.filter(order=order, operation="update_line").exists())

    def test_expected_price_rejects_stale_catalog_and_preserves_a_draft_snapshot(self):
        root, opened = self.open()
        office = self.login("ADMIN", "Office")
        quote = self.selection(opened["version"], expected_unit_minor=1200)
        price_path = f"/api/menu/variants/{self.variant.pk}/"
        fields = {"name": self.variant.name}
        self.write("put", price_path, fields | {"price_minor": MONEY_MAX + 1}, client=office, status=400)
        self.write("put", price_path, fields | {"price_minor": 1400}, client=office)
        stale = self.post(self.pos, root + "lines/", quote)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["code"], "price_changed")
        self.assertFalse(OrderLine.objects.filter(order_id=opened["order_id"]).exists())
        line = self.draft(root, opened["version"], expected_unit_minor=1600)
        self.write("put", price_path, fields | {"price_minor": 1800}, client=office)
        self.write("patch", root + f"lines/{line['line_no']}/",
                   {"version": line["version"], "quantity": 2, "expected_unit_minor": 1600})
        snapshot = OrderLine.objects.get(order_id=opened["order_id"], line_no=line["line_no"])
        self.assertEqual((snapshot.base_price_minor, snapshot.quantity), (1400, 2))
        stop_path = f"/api/menu/modifiers/{self.modifier.pk}/availability/"
        self.successful(self.login("COOK"), stop_path, {"is_available": False})
        self.write("patch", root + f"lines/{line['line_no']}/", {
            "version": line["version"] + 1, "quantity": 3, "expected_unit_minor": 1600,
        }, status=400)
        snapshot.refresh_from_db()
        self.assertEqual((snapshot.base_price_minor, snapshot.quantity), (1400, 2))
        invalid = self.post(self.pos, root + "payment/", {
            "version": line["version"] + 1, "expected_total_minor": MONEY_MAX + 1,
            "method": "CASHLESS", "cash_minor": 0, "card_minor": MONEY_MAX + 1, "cash_received_minor": 0,
        })
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("expected_total_minor", invalid.json()["fields"])

    def test_paid_takeaway_is_immutable(self):
        root, opened = self.open(channel="TAKEAWAY")
        admin = self.login("ADMIN")
        self.assertEqual(self.post(admin, root + "move/", {"version": 1, "table_id": self.table.pk}).status_code, 409)
        self.assertEqual(self.post(admin, root + "responsible/",
                                  {"version": 1, "responsible_id": self.waiter.pk}).status_code, 409)
        discount = self.successful(admin, root + "discount/", {
            "version": 1, "discount_bp": 1250, "reason": "Скидка на заказ",
        })
        batch = self.send(root, self.draft(root, discount["version"]))
        kitchen = self.login("COOK")
        ready = self.successful(kitchen, root + "lines/1/ready/", current_version(batch))
        served = self.successful(self.pos, root + "lines/1/serve/", current_version(ready) | {"target_state": "SERVED"})
        bill = self.successful(self.pos, root + "bill/", current_version(served))
        self.assertEqual(bill["total_minor"], 1050)
        paid = self.successful(self.pos, root + "payment/", current_version(bill) | {
            "expected_total_minor": 1050, "method": "CASHLESS", "cash_minor": 0, "card_minor": 1050,
            "cash_received_minor": 0,
        })
        order_version = current_version(paid)
        self.write("patch", root + "lines/1/", order_version | {"guest_no": None}, status=409)
        self.assertEqual(self.post(self.pos, root + "guests/", order_version).status_code, 409)
        self.assertEqual(self.post(admin, root + "cancel/", order_version | {"reason": "Отмена"}).status_code, 409)
        self.assertEqual(self.post(admin, root + "discount/",
                                  order_version | {"discount_bp": 0, "reason": "Отмена"}).status_code, 409)
        self.assertEqual(SalesOrder.objects.get(pk=opened["order_id"]).version, paid["version"])
        self.assertEqual(self.get(self.pos, root + "sale/").json()["total_minor"], 1050)


def current_version(receipt):
    return {"version": receipt["version"]}
