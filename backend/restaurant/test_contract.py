from uuid import uuid4

from django.utils import timezone
from drf_spectacular.generators import SchemaGenerator
from jsonschema import Draft4Validator

from . import api_serializers as inputs
from .models import (
    AuditEvent,
    Employee,
    IdempotentCommand,
    KitchenBatch,
    MenuVariant,
    OrderGuest,
    OrderLine,
    Payment,
    SalesOrder,
)
from .test_api import APIBase


def json_schema(value):
    if isinstance(value, list):
        return [json_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: json_schema(item) for key, item in value.items() if key != "nullable"}
    if value.get("nullable") and "type" in value:
        # OpenAPI 3.0 adds null to the declared type, while enum still applies.
        result["type"] = [value["type"], "null"]
    return result


class ContractTests(APIBase):
    def assert_contract(self, schema, path, method, response):
        responses = schema["paths"][path][method]["responses"]
        code = str(response.status_code)
        self.assertIn(code, responses)
        content = responses[code].get("content")
        if content is None:
            self.assertEqual(response.content, b"")
            return
        contract = {
            "$ref": "#/response",
            "response": json_schema(content["application/json"]["schema"]),
            "components": json_schema(schema["components"]),
        }
        Draft4Validator(contract).validate(response.json())

    def test_menu_contract_accepts_priced_kitchen_and_overlapping_empty_shapes(self):
        schema = SchemaGenerator().get_schema(public=True)
        self.assertEqual(schema["openapi"], "3.0.3")
        waiter = self.login("WAITER")
        kitchen = self.login("COOK")
        finance = self.get(waiter, "/api/menu/")
        safe = self.get(kitchen, "/api/menu/")
        for response in (finance, safe):
            self.assertEqual(response.status_code, 200)
            self.assert_contract(schema, "/api/menu/", "get", response)
        self.assertIn("price_minor", finance.json()[0]["items"][0]["variants"][0])
        self.assertNotIn("price_minor", safe.json()[0]["items"][0]["variants"][0])
        MenuVariant.objects.filter(pk=self.variant.pk).update(archived_at=timezone.now())
        empty_variants = self.get(kitchen, "/api/menu/")
        self.assertEqual(empty_variants.json()[0]["items"][0]["variants"], [])
        self.assert_contract(schema, "/api/menu/", "get", empty_variants)

    def test_command_error_floor_and_session_responses_match_schema(self):
        schema = SchemaGenerator().get_schema(public=True)
        waiter = self.login("WAITER")
        free = self.get(waiter, "/api/floor/")
        self.assertIsNone(free.json()[0]["order"])
        self.assert_contract(schema, "/api/floor/", "get", free)
        body = {"table_id": self.table.pk}
        opened = self.post(waiter, "/api/orders/", body)
        conflict = self.post(waiter, "/api/orders/", body)
        invalid = self.post(waiter, "/api/orders/", {"table_id": True})
        for expected, response in ((201, opened), (409, conflict), (400, invalid)):
            self.assertEqual(response.status_code, expected)
            self.assert_contract(schema, "/api/orders/", "post", response)
        self.assert_contract(schema, "/api/floor/", "get", self.get(waiter, "/api/floor/"))
        me = self.get(waiter, "/api/auth/me/")
        self.assert_contract(schema, "/api/auth/me/", "get", me)
        logout = self.post(waiter, "/api/auth/logout/", {})
        self.assertEqual(logout.status_code, 204)
        self.assert_contract(schema, "/api/auth/logout/", "post", logout)
        self.assert_contract(schema, "/api/auth/me/", "get", self.get(waiter, "/api/auth/me/"))

    def test_paid_and_zero_sales_match_contract(self):
        schema = SchemaGenerator().get_schema(public=True)
        waiter = self.login("WAITER")
        for total in (0, 1200):
            with self.subTest(total=total):
                moment = timezone.now()
                order = SalesOrder.objects.create(
                    channel="DINE_IN", table=self.table, responsible=self.waiter,
                    responsible_name=self.waiter.display_name, created_by=self.waiter, state="CLOSED",
                    bill_requested_at=moment, closed_at=moment, closed_total_minor=total,
                )
                OrderGuest.objects.create(order=order, guest_no=1)
                KitchenBatch.objects.create(order=order, batch_no=1, sent_by=self.waiter, sent_at=moment)
                OrderLine.objects.create(
                    order=order, line_no=1, guest_no=1, batch_no=1, variant=self.variant,
                    item_name=self.item.name, variant_name=self.variant.name, base_price_minor=total,
                    quantity=1, state="SERVED", course_released_at=moment, ready_at=moment, served_at=moment,
                )
                if total:
                    Payment.objects.create(order=order, amount_minor=total, method="CASHLESS", cash_minor=0,
                                           card_minor=total, cash_received_minor=0, received_by=self.waiter)
                response = self.get(waiter, f"/api/orders/{order.pk}/sale/")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["payment"] is None, total == 0)
                self.assertEqual(response.json()["subtotal_minor"], total)
                self.assert_contract(schema, "/api/orders/{order_id}/sale/", "get", response)

    def test_payment_returns_sale_and_replays_only_for_the_executor_in_the_original_module(self):
        schema = SchemaGenerator().get_schema(public=True)
        admin = self.login("ADMIN", "POS")
        waiter = self.login("WAITER", "POS")
        colleague = Employee.objects.create(username="responsible", display_name="Другой официант",
                                            pin_lookup="f" * 64, password="!", role="WAITER")
        endpoint = "/api/orders/{order_id}/payment/"
        for total, executor, other, history_status in ((1200, admin, waiter, 403), (0, waiter, admin, 404)):
            with self.subTest(total=total):
                moment = timezone.now()
                order = SalesOrder.objects.create(
                    channel="DINE_IN", table=self.table, responsible=colleague,
                    responsible_name=colleague.display_name, created_by=colleague, state="OPEN",
                    created_at=moment, bill_requested_at=moment,
                )
                OrderGuest.objects.create(order=order, guest_no=1)
                KitchenBatch.objects.create(order=order, batch_no=1, sent_by=colleague, sent_at=moment)
                OrderLine.objects.create(
                    order=order, line_no=1, guest_no=1, batch_no=1, variant=self.variant,
                    item_name=self.item.name, variant_name=self.variant.name, base_price_minor=total,
                    quantity=1, state="SERVED", course_released_at=moment, ready_at=moment, served_at=moment,
                )
                path = endpoint.format(order_id=order.pk)
                key = uuid4()
                body = {"version": order.version, "expected_total_minor": total, "method": "CASHLESS" if total else None,
                        "cash_minor": 0, "card_minor": total, "cash_received_minor": 0}
                closed = self.post(executor, path, body, key=key)
                self.assertEqual(closed.status_code, 200, closed.data)
                self.assert_contract(schema, endpoint, "post", closed)
                sale = closed.json()["sale"]
                self.assertEqual(sale["sections"][0]["lines"][0]["line_total_minor"], total)
                self.assertEqual(sale["responsible_name"], colleague.display_name)
                self.assertEqual(sale["payment"] is None, total == 0)
                self.assertNotIn("_payment_module", closed.json())
                self.assertEqual(self.post(executor, path, body, key=key).json(), closed.json())
                self.assertEqual(self.post(executor, path, body | {"version": order.version + 1}, key=key).status_code, 409)
                self.assertEqual(self.post(other, path, body, key=key).status_code, 409)
                self.assertEqual(self.get(executor, f"/api/orders/{order.pk}/sale/").status_code, history_status)
                self.assertEqual(self.get(executor, f"/api/history/{order.pk}/").status_code, history_status)
                if total == 0:
                    self.login("WAITER", "Waiter", client=executor)
                    self.assertEqual(self.post(executor, path, body, key=key).status_code, 404)
                self.assertEqual(Payment.objects.filter(order=order).count(), int(total > 0))
                self.assertEqual(IdempotentCommand.objects.filter(order=order, operation="close").count(), 1)
                self.assertEqual(AuditEvent.objects.filter(order=order, action="ORDER_CLOSED").count(), 1)

    def test_takeaway_and_line_changes_match_contract(self):
        schema = SchemaGenerator().get_schema(public=True)
        pos = self.login("WAITER", "POS")
        opened = self.post(pos, "/api/orders/", {"channel": "TAKEAWAY"})
        self.assertEqual(opened.status_code, 201)
        self.assert_contract(schema, "/api/orders/", "post", opened)
        self.assert_contract(schema, "/api/orders/", "get", self.get(pos, "/api/orders/?channel=TAKEAWAY"))
        root = f"/api/orders/{opened.json()['order_id']}/"
        line = self.post(pos, root + "lines/", {
            "version": 1, "variant_id": self.variant.pk, "quantity": 1,
            "modifiers": [{"id": self.modifier.pk, "quantity": 1}],
        })
        self.assertEqual(line.status_code, 201)
        self.assert_contract(schema, "/api/orders/{order_id}/lines/", "post", line)
        for version, changes in ((2, {"guest_no": None}), (3, {"quantity": 0})):
            response = pos.patch(
                root + "lines/1/", {"version": version, **changes}, format="json", secure=True,
                HTTP_X_CSRFTOKEN=self.csrf(pos), HTTP_REFERER="https://testserver/",
                HTTP_IDEMPOTENCY_KEY=str(uuid4()),
            )
            self.assertEqual(response.status_code, 200)
            self.assert_contract(schema, "/api/orders/{order_id}/lines/{line_no}/", "patch", response)
        self.assert_contract(schema, "/api/orders/{order_id}/", "get", self.get(pos, root))

    def test_office_availability_and_batch_contracts(self):
        schema = SchemaGenerator().get_schema(public=True)
        office = self.login("ADMIN", "Office")
        cook = self.login("COOK")
        waiter = self.login("WAITER")
        path = "/api/menu/categories/"
        created = self.post(office, path, {"name": "Чай", "sort_order": 5})
        self.assertEqual(created.status_code, 201)
        self.assert_contract(schema, path, "post", created)
        path = "/api/menu/modifiers/{object_id}/availability/"
        for payload in ({"is_available": True}, {"extra_minor": 1}):
            response = self.post(cook, path.format(object_id=self.modifier.pk), payload)
            self.assert_contract(schema, path, "post", response)
        order = self.successful(waiter, "/api/orders/", {"table_id": self.table.pk}, 201)
        root = f"/api/orders/{order['order_id']}/"
        line = self.successful(waiter, root + "lines/", {
            "version": order["version"], "variant_id": self.variant.pk, "quantity": 1,
            "modifiers": [{"id": self.modifier.pk, "quantity": 1}],
        }, 201)
        body = {"version": line["version"], "line_nos": [line["line_no"]]}
        batch = self.successful(waiter, root + "batches/", body, 201)
        ready = self.post(cook, root + "batches/1/ready/", dict(body, version=batch["version"]))
        self.assertEqual(ready.status_code, 200)
        self.assert_contract(schema, "/api/orders/{order_id}/batches/{batch_no}/ready/", "post", ready)

    def test_staff_history_and_audit_contracts(self):
        schema = SchemaGenerator().get_schema(public=True)
        office = self.login("ADMIN", "Office")
        staff = "/api/employees/"
        self.assert_contract(schema, staff, "get", self.get(office, staff))
        created = self.post(office, staff, {"display_name": "Новый", "role": "COOK", "pin": "0036"})
        self.assertEqual(created.status_code, 201)
        self.assert_contract(schema, staff, "post", created)
        waiter = self.login("WAITER")
        opened = self.successful(waiter, "/api/orders/", {"table_id": self.table.pk}, 201)
        order_id = opened["order_id"]
        self.successful(waiter, f"/api/orders/{order_id}/cancel/", {"version": opened["version"]})
        for path in ("/api/audit/", "/api/history/", "/api/history/{order_id}/"):
            response = self.get(office, path.format(order_id=order_id))
            self.assertEqual(response.status_code, 200)
            self.assert_contract(schema, path, "get", response)
        self.assertIn("text/csv", schema["paths"]["/api/reports/sales/csv/"]["get"]["responses"]["200"]["content"])

    def test_command_body_requirements(self):
        schema = SchemaGenerator().get_schema(public=True)
        for path, operations in schema["paths"].items():
            for method, operation in operations.items():
                headers = {p["name"]: p for p in operation.get("parameters", []) if p["in"] == "header"}
                if "Idempotency-Key" in headers:
                    with self.subTest(path=path, method=method):
                        context = headers["X-RestoFlow-Command-Context"]
                        self.assertEqual(context["schema"]["type"], "string")
                        self.assertFalse(context.get("required", False))
        cases = [
            ("/api/orders/", "post", inputs.OpenTableInput,
             [{"table_id": 1}, {"table_id": 2, "responsible_id": 5}, {"channel": "DINE_IN", "table_id": 1},
              {"channel": "DINE_IN", "table_id": 2, "responsible_id": 5}, {"channel": "TAKEAWAY"}],
             [{}, {"channel": "DINE_IN"}, {"channel": "TAKEAWAY", "table_id": 1},
              {"channel": "TAKEAWAY", "responsible_id": 4}, {"table_id": 1, "unknown": True}]),
            ("/api/orders/{order_id}/lines/{line_no}/", "patch", inputs.EditLineInput,
             [{"version": 1, "guest_no": None}, {"version": 2, "quantity": 0},
              {"version": 3, "variant_id": 2, "modifiers": [{"id": 4, "quantity": 1}]}],
             [{}, {"version": 1}, {"quantity": 2}, {"version": 0, "quantity": 2},
              {"version": 1, "quantity": 0, "comment": "x"}, {"version": 1, "unknown": 1}]),
            ("/api/employees/{employee_id}/", "patch", inputs.StaffEditInput,
             [{"is_active": False}, {"role": "COOK"}, {"display_name": "Имя", "is_active": True}],
             [{}, {"display_name": ""}, {"display_name": "  "}, {"role": "OTHER"}, {"is_active": 1}, {"pin": "0000"}]),
        ]
        for path, method, serializer, valid, invalid in cases:
            with self.subTest(path=path):
                operation = schema["paths"][path][method]
                headers = {p["name"]: p["schema"] for p in operation["parameters"]
                           if p["in"] == "header" and p.get("required", False)}
                self.assertEqual(headers["Idempotency-Key"]["format"], "uuid")
                self.assertIn("X-CSRFToken", headers)
                body = operation["requestBody"]
                self.assertTrue(body.get("required"))
                validator = Draft4Validator({"$ref": "#/body", "components": json_schema(schema["components"]),
                                             "body": json_schema(body["content"]["application/json"]["schema"])})
                for sample in valid + invalid:
                    self.assertEqual(serializer(data=sample).is_valid(), sample in valid, sample)
                    self.assertEqual(validator.is_valid(sample), sample in valid, sample)
        self.assertIn("variant_id", schema["components"]["schemas"]["OrderLineResponse"]["required"])
        self.assertNotIn("variant_id", schema["components"]["schemas"]["KitchenLine"]["properties"])
        self.assert_contract(schema, "/api/pos/waiters/", "get",
                             self.get(self.login("ADMIN", "POS"), "/api/pos/waiters/"))
