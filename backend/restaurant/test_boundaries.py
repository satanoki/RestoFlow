from uuid import uuid4

from rest_framework.test import APIClient

from .models import (
    AuditEvent,
    DiningTable,
    Employee,
    IdempotentCommand,
    ItemModifier,
    MenuItem,
    MenuVariant,
    OrderLine,
    Payment,
    SalesOrder,
)
from .test_api import APIBase


class APIBoundaryTests(APIBase):
    def test_write_needs_a_current_session_and_csrf(self):
        body = {"table_id": self.table.pk}
        anonymous = APIClient(enforce_csrf_checks=True)
        self.assertEqual(self.post(anonymous, "/api/orders/", body).status_code, 401)
        waiter = self.login("WAITER")
        denied = waiter.post("/api/orders/", body, format="json", secure=True, HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        self.assertEqual(denied.status_code, 403)
        Employee.objects.filter(pk=self.waiter.pk).update(is_active=False)
        self.assertEqual(self.post(waiter, "/api/orders/", body).status_code, 401)
        self.assertFalse(SalesOrder.objects.exists())
        self.assertFalse(AuditEvent.objects.exists())
        self.assertFalse(IdempotentCommand.objects.exists())

    def test_command_context_blocks_session_switch_after_client_check(self):
        client = self.login("WAITER", "POS")
        original_session = self.get(client, "/api/auth/me/").json()
        token = self.csrf(client)
        csrf_cookie = client.cookies["csrftoken"].value
        key = str(uuid4())
        path = "/api/orders/"
        body = {"channel": "TAKEAWAY"}
        headers = {
            "HTTP_X_CSRFTOKEN": token,
            "HTTP_X_RESTOFLOW_COMMAND_CONTEXT": f"{original_session['id']}:POS",
            "HTTP_IDEMPOTENCY_KEY": key,
            "HTTP_ORIGIN": "https://testserver",
        }
        created = client.post(path, body, format="json", secure=True, **headers)
        self.assertEqual(created.status_code, 201)
        replay = client.post(path, body, format="json", secure=True, **headers)
        self.assertEqual(replay.status_code, 201)
        self.assertEqual(replay.json(), created.json())
        audit_count = AuditEvent.objects.count()

        for role, module in (("ADMIN", "POS"), ("WAITER", "Waiter")):
            with self.subTest(role=role, module=module):
                self.login(role, module, client=client)
                self.assertEqual(client.post(path, body, format="json", secure=True, **headers).status_code, 403)
                # An earlier CSRF response can restore its cookie after the login response.
                client.cookies["csrftoken"] = csrf_cookie
                blocked = client.post(path, body, format="json", secure=True, **headers)
                self.assertEqual(blocked.status_code, 409)
                self.assertEqual(blocked.json()["code"], "session_context_changed")

        self.assertEqual(SalesOrder.objects.count(), 1)
        self.assertEqual(IdempotentCommand.objects.count(), 1)
        self.assertEqual(AuditEvent.objects.count(), audit_count)

    def test_strict_line_input_and_variants(self):
        waiter = self.login("WAITER")
        order = self.successful(waiter, "/api/orders/", {"table_id": self.table.pk}, status=201)
        path = f"/api/orders/{order['order_id']}/lines/"
        parameters = {
            "version": order["version"], "variant_id": self.variant.pk, "quantity": 1,
            "modifiers": [{"id": self.modifier.pk, "quantity": 1}],
        }
        cases = (
            ({"quantity": True}, 400), ({"quantity": "1"}, 400), ({"quantity": 2**31}, 400),
            ({"course_no": 4}, 400), ({"version": "1"}, 400), ({"version": 2}, 409),
            ({"variant_id": self.variant.pk + 100}, 404), ({"guest_no": 2}, 400),
            ({"modifiers": parameters["modifiers"] * 2}, 400), ({"price_minor": 1}, 400),
        )
        for change, expected in cases:
            with self.subTest(change=change):
                self.assertEqual(self.post(waiter, path, parameters | change).status_code, expected)
        self.assertFalse(OrderLine.objects.exists())
        self.assertEqual(SalesOrder.objects.get(pk=order["order_id"]).version, order["version"])
        self.assertEqual(AuditEvent.objects.count(), 1)

    def test_catalog_price_changes_keep_snapshots_and_stock_is_rechecked_at_send(self):
        waiter = self.login("WAITER")
        order = self.successful(waiter, "/api/orders/", {"table_id": self.table.pk}, status=201)
        root = f"/api/orders/{order['order_id']}/"
        request = {"variant_id": self.variant.pk, "quantity": 1,
                   "modifiers": [{"id": self.modifier.pk, "quantity": 1}]}
        old = self.successful(waiter, root + "lines/", request | {"version": order["version"]}, status=201)
        MenuVariant.objects.filter(pk=self.variant.pk).update(price_minor=1600)
        ItemModifier.objects.filter(pk=self.modifier.pk).update(extra_minor=300)
        new = self.successful(waiter, root + "lines/", request | {"version": old["version"]}, status=201)
        numbers = [old["line_no"], new["line_no"]]
        self.assertNotEqual(*numbers)
        send = {"version": new["version"], "line_nos": numbers}
        for model, pk in ((MenuItem, self.item.pk), (MenuVariant, self.variant.pk), (ItemModifier, self.modifier.pk)):
            with self.subTest(model=model.__name__):
                model.objects.filter(pk=pk).update(is_available=False)
                self.assertEqual(self.post(waiter, root + "batches/", send).status_code, 409)
                model.objects.filter(pk=pk).update(is_available=True)
        self.successful(waiter, root + "batches/", send, status=201)
        body = self.get(waiter, root).json()
        self.assertEqual([line["base_price_minor"] for line in body["lines"]], [1000, 1600])
        self.assertEqual([line["line_total_minor"] for line in body["lines"]], [1200, 1900])
        self.assertEqual(body["total_minor"], 3100)

    def test_cross_order_line_and_premature_payment_are_rejected(self):
        waiter = self.login("WAITER")
        kitchen = self.login("COOK")
        first = self.successful(waiter, "/api/orders/", {"table_id": self.table.pk}, status=201)
        second_table = DiningTable.objects.create(label="2", grid_col=1, grid_row=0)
        second = self.successful(waiter, "/api/orders/", {"table_id": second_table.pk}, status=201)
        first_path = f"/api/orders/{first['order_id']}/"
        second_path = f"/api/orders/{second['order_id']}/"
        line = self.successful(waiter, first_path + "lines/", {
            "version": first["version"], "variant_id": self.variant.pk, "quantity": 1,
            "modifiers": [{"id": self.modifier.pk, "quantity": 1}],
        }, status=201)
        line_no = line["line_no"]
        invalid_batch = self.post(waiter, second_path + "batches/", {"version": second["version"], "line_nos": [line_no]})
        self.assertEqual(invalid_batch.status_code, 409)
        self.assertEqual(self.post(kitchen, second_path + f"lines/{line_no}/ready/",
                                   {"version": second["version"]}).status_code, 404)
        self.assertEqual(self.post(waiter, first_path + f"lines/{line_no}/serve/",
                                   {"version": line["version"], "target_state": "SERVED"}).status_code, 409)
        batch = self.successful(waiter, first_path + "batches/",
                                {"version": line["version"], "line_nos": [line_no]}, status=201)
        bill = self.successful(waiter, first_path + "bill/", {"version": batch["version"]})
        response = self.post(waiter, first_path + "payment/", {
            "version": bill["version"], "method": "MIXED", "expected_total_minor": 1200,
            "cash_minor": 500, "card_minor": 700, "cash_received_minor": 500,
        })
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Payment.objects.exists())
        self.assertEqual(SalesOrder.objects.get(pk=first["order_id"]).version, bill["version"])

    def test_kitchen_endpoints_omit_financial_fields_recursively(self):
        waiter = self.login("WAITER")
        cook = self.login("COOK")
        admin_kitchen = self.login("ADMIN", "Kitchen")
        order = self.successful(waiter, "/api/orders/", {"table_id": self.table.pk}, status=201)
        root = f"/api/orders/{order['order_id']}/"
        line = self.successful(waiter, root + "lines/", {
            "version": order["version"], "variant_id": self.variant.pk, "quantity": 1,
            "modifiers": [{"id": self.modifier.pk, "quantity": 1}],
        }, status=201)
        batch = self.successful(waiter, root + "batches/",
                                {"version": line["version"], "line_nos": [line["line_no"]]}, status=201)
        for kitchen in (cook, admin_kitchen):
            for path in ("/api/auth/me/", "/api/auth/csrf/", "/api/menu/", "/api/kitchen/batches/"):
                response = self.get(kitchen, path)
                self.assertEqual(response.status_code, 200)
                self.assert_no_finance(response.json())
            for path in (root, root + "bill/", root + "sale/", "/api/floor/"):
                self.assertEqual(self.get(kitchen, path).status_code, 403)
        path = root + f"lines/{line['line_no']}/ready/"
        ready = self.successful(cook, path, {"version": batch["version"]})
        self.assert_no_finance(ready)
        self.assertEqual(ready["state"], "READY")

    def assert_no_finance(self, payload):
        if isinstance(payload, list):
            for item in payload:
                self.assert_no_finance(item)
        elif isinstance(payload, dict):
            for key, value in payload.items():
                self.assertNotRegex(key, r"price|minor|payment|discount|total|cash|card|change")
                self.assert_no_finance(value)

    def test_batch_ready_mixed_states_polling_and_replay_scope(self):
        waiter = self.login("WAITER")
        cook = self.login("COOK")
        admin = self.login("ADMIN", "POS")
        order = self.successful(waiter, "/api/orders/", {"table_id": self.table.pk}, 201)
        root = f"/api/orders/{order['order_id']}/"
        queue = "/api/kitchen/batches/"
        for path in (root, "/api/orders/", "/api/floor/", "/api/menu/", queue):
            response = self.get(cook if path == queue else waiter, path)
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.get(cook, queue).json(), [])
        version = order["version"]
        for numbers in ([1, 2, 3, 4, 5, 6], [7]):
            for number in numbers:
                line = self.successful(waiter, root + "lines/", {
                    "version": version, "variant_id": self.variant.pk, "quantity": 1, "comment": str(number),
                    "course_no": int(number == 3), "modifiers": [{"id": self.modifier.pk, "quantity": 1}],
                }, 201)
                version = line["version"]
            version = self.successful(waiter, root + "batches/", {"version": version, "line_nos": numbers}, 201)["version"]
        sent = self.get(cook, queue).json()[0]["sent_at"]
        for number in [4, 5]:
            version = self.successful(cook, root + f"lines/{number}/ready/", {"version": version})["version"]
        version = self.successful(waiter, root + "lines/5/serve/",
                                  {"version": version, "target_state": "SERVED"})["version"]
        version = self.successful(admin, root + "lines/6/cancel/",
                                  {"version": version, "reason": "Ошибка"})["version"]
        path = root + "batches/1/ready/"
        key = uuid4()
        data = {"version": version, "line_nos": [2, 1]}
        for payload, code in [(dict(data, line_nos=[1]), 409), (dict(data, line_nos=[1, 2, 3]), 409),
                              (dict(data, line_nos=[1, 2, 7]), 409), (dict(data, line_nos=[1, 1]), 400),
                              (dict(data, version=version - 1), 409), (dict(data, price_minor=12), 400)]:
            self.assert_no_finance(self.successful(cook, path, payload, code))
        self.successful(waiter, path, data, 403)
        self.successful(admin, path, data, 403)
        self.successful(cook, root + "batches/99/ready/", data, 404)
        receipt = self.successful(cook, path, data, key=key)
        self.assert_no_finance(receipt)
        self.assertEqual(receipt["version"], version + 1)
        self.assertEqual(receipt["line_nos"], [1, 2])
        self.assertEqual(self.successful(cook, path, data, key=key), receipt)
        self.assertEqual(AuditEvent.objects.filter(action="BATCH_READY").count(), 1)
        self.assertEqual(list(OrderLine.objects.order_by("line_no").values_list("state", flat=True)),
                         ["READY", "READY", "QUEUED", "READY", "SERVED", "CANCELLED", "QUEUED"])
        self.assertEqual(self.get(waiter, root).json()["version"], version + 1)
        pending = self.get(cook, queue).json()
        self.assertEqual(len(pending), 2)
        self.assertEqual(pending[0]["sent_at"], sent)
        self.assert_no_finance(pending)
        self.successful(cook, path, dict(data, version=version + 1), 409)
        released = self.successful(waiter, root + "courses/1/release/", {"version": version + 1})
        done = self.successful(self.login("ADMIN", "Kitchen"), path,
                               {"version": released["version"], "line_nos": [3]})
        self.assertEqual([b["batch_no"] for b in self.get(cook, queue).json()], [2])
        self.successful(admin, root + "cancel/", {"version": done["version"], "reason": "Отказ"})
        self.assert_no_finance(self.successful(cook, path, data, 404, key=key))

    def test_closed_order_replays_original_line_ready_receipt(self):
        self.assert_closed_order_ready_replay("COOK", batch_ready=False)

    def test_closed_order_replays_original_batch_ready_receipt(self):
        self.assert_closed_order_ready_replay("ADMIN", batch_ready=True)

    def assert_closed_order_ready_replay(self, role, *, batch_ready):
        waiter = self.login("WAITER")
        executor = self.login(role, "Kitchen")
        executor_id = self.get(executor, "/api/auth/me/").json()["id"]
        headers = {"HTTP_X_RESTOFLOW_COMMAND_CONTEXT": f"{executor_id}:Kitchen"}
        order = self.successful(waiter, "/api/orders/", {"table_id": self.table.pk}, 201)
        order_id, version = order["order_id"], order["version"]
        root = f"/api/orders/{order_id}/"
        line_nos = []
        for number in range(2 if batch_ready else 1):
            line = self.successful(waiter, root + "lines/", {
                "version": version, "variant_id": self.variant.pk, "quantity": 1,
                "comment": str(number), "modifiers": [{"id": self.modifier.pk, "quantity": 1}],
            }, 201)
            version = line["version"]
            line_nos.append(line["line_no"])
        batch = self.successful(waiter, root + "batches/", {"version": version, "line_nos": line_nos}, 201)
        resource, number = ("batches", batch["batch_no"]) if batch_ready else ("lines", line_nos[0])
        path = f"{root}{resource}/{number}/ready/"
        data = {"version": batch["version"]}
        if batch_ready:
            data["line_nos"] = line_nos

        key = uuid4()
        # Capture the server response for comparison, as if Kitchen never received it.
        original = self.successful(executor, path, data, key=key, **headers)
        version = original["version"]
        for line_no in line_nos:
            served = self.successful(waiter, root + f"lines/{line_no}/serve/",
                                     {"version": version, "target_state": "SERVED"})
            version = served["version"]
        bill = self.successful(waiter, root + "bill/", {"version": version})
        total = bill["total_minor"]
        closed = self.successful(waiter, root + "payment/", {
            "version": bill["version"], "expected_total_minor": total, "method": "CASHLESS",
            "cash_minor": 0, "card_minor": total, "cash_received_minor": 0,
        })
        closed_order = SalesOrder.objects.filter(pk=order_id)
        lines = OrderLine.objects.filter(order_id=order_id).order_by("line_no")
        order_before, lines_before = closed_order.values().get(), list(lines.values())
        audit_count = AuditEvent.objects.count()
        receipt_count = IdempotentCommand.objects.count()
        payment_count = Payment.objects.count()

        reloaded = self.login(role, "Kitchen")
        self.assertEqual(self.get(reloaded, "/api/kitchen/batches/").json(), [])
        self.assertEqual(self.get(reloaded, root).status_code, 403)
        self.assertEqual(self.get(reloaded, root + "sale/").status_code, 403)
        actual = self.successful(reloaded, path, data, key=key, **headers)
        self.assertEqual(actual, original)
        self.assert_no_finance(actual)
        self.assert_no_finance(self.successful(reloaded, path, dict(data, version=version), 409, key=key, **headers))
        if batch_ready:
            self.successful(reloaded, path, dict(data, line_nos=line_nos[:1]), 409, key=key, **headers)
        different_target = f"{root}{resource}/{number + 1}/ready/"
        self.successful(reloaded, different_target, data, 409, key=key, **headers)
        self.successful(reloaded, path, dict(data, version=closed["version"]), 409, **headers)

        other = self.login("ADMIN" if role == "COOK" else "COOK", "Kitchen")
        self.assert_no_finance(self.successful(other, path, data, 409, key=key))
        wrong_context = self.successful(other, path, data, 409, key=key, **headers)
        self.assertEqual(wrong_context["code"], "session_context_changed")
        if role == "ADMIN":
            self.successful(self.login("ADMIN", "POS"), path, data, 403, key=key)
        Employee.objects.filter(pk=executor_id).update(is_active=False)
        self.successful(reloaded, path, data, 401, key=key, **headers)

        self.assertEqual(closed_order.values().get(), order_before)
        self.assertEqual(order_before["version"], closed["version"])
        self.assertEqual(list(lines.values()), lines_before)
        self.assertTrue(all(line["state"] == OrderLine.State.SERVED for line in lines_before))
        self.assertEqual(AuditEvent.objects.count(), audit_count)
        self.assertEqual(IdempotentCommand.objects.count(), receipt_count)
        self.assertEqual(Payment.objects.count(), payment_count)

    def test_kitchen_stop_errors_and_replays_are_finance_free(self):
        cook = self.login("COOK")
        path = f"/api/menu/variants/{self.variant.pk}/availability/"
        key = uuid4()
        for data, status in [({"price_minor": 42}, 400), ({"is_available": False}, 200),
                             ({"is_available": False}, 200), ({"is_available": True}, 409)]:
            self.assert_no_finance(self.successful(cook, path, data, status, key=key))
        self.assert_no_finance(self.get(cook, "/api/menu/").json())
