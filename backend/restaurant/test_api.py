import json
import os
from datetime import timedelta
from io import StringIO
from traceback import format_exception, walk_tb
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.signals import user_login_failed
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import RequestFactory, TestCase
from django.utils import timezone
from django.views.debug import SafeExceptionReporterFilter, get_exception_reporter_class
from rest_framework.test import APIClient

from .access import PinBackend, digest, pin_hashes, pin_keys
from .dal import consume_pin_attempt
from .models import (
    AuditEvent,
    DiningTable,
    Employee,
    IdempotentCommand,
    ItemModifier,
    ItemModifierGroup,
    KitchenBatch,
    MenuCategory,
    MenuItem,
    MenuVariant,
    OrderGuest,
    OrderLine,
    Payment,
    PinAttemptBucket,
    SalesOrder,
)

# Fictitious inputs for the transient PostgreSQL test database.
TEST_ENV = {
    "RESTOFLOW_PIN_LOOKUP_KEY": "test-lookup-" * 4,
    "RESTOFLOW_PIN_VERIFY_KEY": "test-verify-" * 4,
    "RESTOFLOW_DEMO_WAITER_PIN": "0123",
    "RESTOFLOW_DEMO_COOK_PIN": "0234",
    "RESTOFLOW_DEMO_ADMIN_PIN": "0345",
}


class APIBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        with patch.dict(os.environ, TEST_ENV):
            call_command("seed_demo_employees", stdout=StringIO())
        cls.waiter = Employee.objects.get(role="WAITER")
        cls.table = DiningTable.objects.create(label="1", grid_col=0, grid_row=0)
        cls.category = MenuCategory.objects.create(name="Выпечка", sort_order=0)
        cls.item = MenuItem.objects.create(category=cls.category, name="Тестовое блюдо", is_available=True)
        cls.variant = MenuVariant.objects.create(item=cls.item, name="Стандартный", is_available=True, price_minor=1000)
        cls.group = ItemModifierGroup.objects.create(variant=cls.variant, name="Добавка", min_choices=1, max_choices=1)
        cls.modifier = ItemModifier.objects.create(group=cls.group, name="Тестовая добавка", extra_minor=200,
                                                   max_quantity=2, is_available=True)

    def setUp(self):
        environment = patch.dict(os.environ, TEST_ENV)
        environment.start()
        self.addCleanup(environment.stop)

    def get(self, client, path):
        return client.get(path, secure=True)

    def csrf(self, client):
        return self.get(client, "/api/auth/csrf/").json()["csrf_token"]

    def post(self, client, path, data, *, key=None, **extra):
        return client.post(path, data, format="json", secure=True, HTTP_X_CSRFTOKEN=self.csrf(client),
                           HTTP_IDEMPOTENCY_KEY=str(key or uuid4()), HTTP_REFERER="https://testserver/", **extra)

    def login(self, role, module=None, client=None, *, pin=None):
        client = client or APIClient(enforce_csrf_checks=True)
        module = module or {"WAITER": "Waiter", "COOK": "Kitchen", "ADMIN": "POS"}[role]
        response = self.post(client, "/api/auth/login/", {
            "pin": TEST_ENV[f"RESTOFLOW_DEMO_{role}_PIN"] if pin is None else pin, "module": module,
        })
        self.assertEqual(response.status_code, 200, response.data)
        return client

    def successful(self, client, path, data, status=200, **extra):
        response = self.post(client, path, data, **extra)
        self.assertEqual(response.status_code, status, response.data)
        return response.json()


class PinSessionTests(APIBase):
    def test_failed_login_signal_masks_pin_and_response_does_not_echo_input(self):
        candidate = "0" + str(827)
        observed = []

        def capture(sender, credentials, **kwargs):
            observed.append(credentials.get("password") == SafeExceptionReporterFilter.cleansed_substitute
                            and candidate not in repr(credentials))

        client = APIClient(enforce_csrf_checks=True)
        user_login_failed.connect(capture, weak=False)
        try:
            response = self.post(client, "/api/auth/login/", {"pin": candidate, "module": "Waiter"})
        finally:
            user_login_failed.disconnect(capture)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(observed, [True])
        self.assertFalse(candidate.encode() in response.content)
        malformed = self.post(client, "/api/auth/login/", {"pin": candidate, "module": candidate})
        self.assertEqual(malformed.status_code, 400)
        self.assertFalse(candidate.encode() in malformed.content)

    def test_pin_backend_masks_sensitive_traceback_locals(self):
        request = RequestFactory().post("/api/auth/login/", secure=True)
        pin = TEST_ENV["RESTOFLOW_DEMO_WAITER_PIN"]
        inspected = []
        with patch("restaurant.access.pin_hashes", side_effect=RuntimeError("Synthetic backend failure")):
            try:
                PinBackend().authenticate(request, password=pin, module="Waiter")
            except RuntimeError as error:
                reporter_filter = SafeExceptionReporterFilter()
                for frame, _ in walk_tb(error.__traceback__):
                    if frame.f_code.co_filename.endswith("access.py") and frame.f_code.co_name == "authenticate":
                        locals_for_report = dict(reporter_filter.get_traceback_frame_variables(request, frame))
                        inspected.append(all(
                            locals_for_report.get(name) == reporter_filter.cleansed_substitute
                            for name in ("password", "keys")
                        ))
        self.assertEqual(inspected, [True])

    def test_json_login_failure_redacts_django_reports_and_error_logs(self):
        client = APIClient(enforce_csrf_checks=True, raise_request_exception=False)
        pin = TEST_ENV["RESTOFLOW_DEMO_WAITER_PIN"]
        keys = pin_keys()
        lookup, transformed = pin_hashes(pin, keys)
        secrets = (pin, lookup, transformed, *(key.decode() for key in keys))
        payload = {"pin": pin, "module": "Waiter"}

        for target in ("restaurant.api_serializers.Pin.to_internal_value", "restaurant.access.check_password"):
            with self.subTest(target=target):
                with (
                    patch(target, side_effect=RuntimeError(" ".join(secrets))),
                    self.assertLogs("django.request", level="ERROR") as logged,
                ):
                    response = self.post(client, "/api/auth/login/", payload)
                self.assertEqual(response.status_code, 500)
                request = response.wsgi_request
                self.assertEqual(request.content_type, "application/json")
                self.assertIsNone(response.exc_info[1].__context__)
                report = get_exception_reporter_class(request)(request, *response.exc_info, is_email=True)
                text = report.get_traceback_text()
                self.assertTrue("Unexpected PIN login failure (RuntimeError)" in text)
                log_traces = ["".join(format_exception(*entry.exc_info)) for entry in logged.records if entry.exc_info]
                self.assertTrue(bool(log_traces))
                for artifact in (text, report.get_traceback_html(), response.content.decode(), *log_traces):
                    self.assertFalse(any(value in artifact for value in secrets), "Login credentials reached diagnostics")

    def test_seed_is_repeatable_and_pin_hashes_are_not_plaintext(self):
        result = StringIO()
        call_command("seed_demo_employees", stdout=result)
        self.assertIn("created=0 matched=3", result.getvalue())
        pin = TEST_ENV["RESTOFLOW_DEMO_WAITER_PIN"]
        lookup, transformed = pin_hashes(pin, pin_keys())
        self.assertEqual(self.waiter.pin_lookup, lookup)
        self.assertNotEqual(self.waiter.password, pin)
        self.assertTrue(check_password(transformed, self.waiter.password))
        with (
            patch.dict(os.environ, {"RESTOFLOW_DEMO_ADMIN_PIN": pin}),
            self.assertRaisesMessage(CommandError, "Demo PINs must be distinct"),
        ):
            call_command("seed_demo_employees", stdout=StringIO())
        self.assertEqual(Employee.objects.count(), 3)

    def test_login_csrf_pin_format_secure_session_and_logout(self):
        client = APIClient(enforce_csrf_checks=True)
        data = {"pin": TEST_ENV["RESTOFLOW_DEMO_WAITER_PIN"], "module": "Waiter"}
        self.assertEqual(client.get("/api/auth/csrf/").status_code, 301)
        self.assertEqual(client.post("/api/auth/login/", data, format="json", secure=True).status_code, 403)
        for invalid in (1234, "１２３４", " 0123", "0123\n"):
            self.assertEqual(self.post(client, "/api/auth/login/", data | {"pin": invalid}).status_code, 400)
        session = client.session
        session["test"] = True
        session.save()
        old_key = client.cookies["sessionid"].value
        old_csrf = self.csrf(client)
        response = self.post(client, "/api/auth/login/", data)
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(client.cookies["sessionid"].value, old_key)
        self.assertTrue(response.cookies["sessionid"]["secure"])
        self.assertTrue(response.cookies["sessionid"]["httponly"])
        self.assertTrue(response.cookies["csrftoken"]["secure"])
        self.assertEqual(self.get(client, "/api/auth/me/").json()["module"], "Waiter")
        blocked = client.post("/api/auth/logout/", {}, format="json", secure=True, HTTP_X_CSRFTOKEN=old_csrf,
                              HTTP_REFERER="https://testserver/")
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(self.post(client, "/api/auth/logout/", {}).status_code, 204)
        self.assertEqual(self.get(client, "/api/auth/me/").status_code, 401)

    def test_uniform_login_errors_and_revoked_version(self):
        client = self.login("WAITER")
        Employee.objects.filter(pk=self.waiter.pk).update(auth_version=2)
        self.assertEqual(self.get(client, "/api/auth/me/").status_code, 401)
        Employee.objects.filter(pk=self.waiter.pk).update(is_active=False)
        rejected = []
        for pin in (TEST_ENV["RESTOFLOW_DEMO_WAITER_PIN"], "0987"):
            response = self.post(client, "/api/auth/login/", {"pin": pin, "module": "Waiter"})
            self.assertEqual(response.status_code, 401)
            rejected.append(response.json())
        self.assertEqual(rejected[0], rejected[1])
        wrong_module = self.post(client, "/api/auth/login/", {
            "pin": TEST_ENV["RESTOFLOW_DEMO_ADMIN_PIN"], "module": "Waiter",
        })
        self.assertEqual(wrong_module.json(), rejected[0])

    def test_atomic_rate_limit_ignores_untrusted_forwarded_header_and_expires(self):
        key = digest(pin_keys()[0], b"pin-source:", "127.0.0.1")
        for _ in range(20):
            self.assertEqual(consume_pin_attempt(key, 20), 0)
        client = APIClient(enforce_csrf_checks=True)
        data = {"pin": TEST_ENV["RESTOFLOW_DEMO_WAITER_PIN"], "module": "Waiter"}
        limited = self.post(client, "/api/auth/login/", data, HTTP_X_FORWARDED_FOR="192.0.2.2")
        self.assertEqual(limited.status_code, 429)
        self.assertGreater(int(limited.headers["Retry-After"]), 0)
        PinAttemptBucket.objects.filter(pk=key).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.post(client, "/api/auth/login/", data).status_code, 200)


class OrderAPITests(APIBase):
    def setUp(self):
        super().setUp()
        self.pos = self.login("WAITER")
        self.kitchen = self.login("COOK")

    def order_path(self, order, suffix=""):
        return f"/api/orders/{order['order_id']}/{suffix}"

    def open(self):
        return self.successful(self.pos, "/api/orders/", {"table_id": self.table.pk}, status=201)

    def draft(self, order, course=0, quantity=2):
        return self.successful(self.pos, self.order_path(order, "lines/"), {
            "version": order["version"], "variant_id": self.variant.pk, "quantity": quantity, "course_no": course,
            "modifiers": [{"id": self.modifier.pk, "quantity": 2}],
        }, status=201)

    def served_with_bill(self):
        order = self.open()
        line = self.draft(order)
        ready = self.successful(self.pos, self.order_path(order, "batches/"),
                                {"version": line["version"], "line_nos": [line["line_no"]]}, status=201)
        bill = self.successful(self.pos, self.order_path(order, "bill/"), {"version": ready["version"]})
        ready = self.successful(self.kitchen, self.order_path(order, f"lines/{line['line_no']}/ready/"),
                                {"version": bill["version"]})
        served = self.successful(self.pos, self.order_path(order, f"lines/{line['line_no']}/serve/"),
                                 {"version": ready["version"], "target_state": "SERVED"})
        return order, bill, served

    def complete_payment(self, method, cash, card, received, expected_change, *, zero=False):
        if zero:
            MenuVariant.objects.filter(pk=self.variant.pk).update(price_minor=0)
            ItemModifier.objects.filter(pk=self.modifier.pk).update(extra_minor=0)
        order, bill, served = self.served_with_bill()
        total = cash + card
        self.assertEqual(bill["total_minor"], total)
        guest_bill = self.get(self.pos, self.order_path(order, "bill/")).json()
        self.assertEqual(guest_bill["sections"][0]["guest_no"], 1)
        self.assertNotIn("comment", guest_bill["sections"][0]["lines"][0])
        pay = {"version": served["version"], "expected_total_minor": total, "method": method,
               "cash_minor": cash, "card_minor": card, "cash_received_minor": received}
        key = uuid4()
        path = self.order_path(order, "payment/")
        result = self.successful(self.pos, path, pay, key=key)
        self.assertEqual(result["change_minor"], expected_change)
        self.assertEqual(self.successful(self.pos, path, pay, key=key), result)
        self.assertEqual(self.post(self.pos, path, pay).status_code, 409)
        self.assertEqual(Payment.objects.filter(order_id=order["order_id"]).count(), 0 if zero else 1)
        self.assertEqual(AuditEvent.objects.filter(action="ORDER_CLOSED").count(), 1)
        sale = self.get(self.pos, self.order_path(order, "sale/")).json()
        self.assertEqual(sale["total_minor"], total)
        self.assertEqual(sale["payment"]["method"] if sale["payment"] else None, method)
        self.assertEqual(self.get(self.pos, "/api/floor/").json()[0]["status"], "FREE")

    def test_cash_full_flow(self):
        self.complete_payment("CASH", 2800, 0, 3000, 200)

    def test_cashless_full_flow(self):
        self.complete_payment("CASHLESS", 0, 2800, 0, 0)

    def test_mixed_full_flow(self):
        self.complete_payment("MIXED", 1000, 1800, 1500, 500)

    def test_zero_total_closes_without_payment(self):
        self.complete_payment(None, 0, 0, 0, 0, zero=True)

    def test_admin_assigns_waiter_and_colleague_does_not_take_ownership(self):
        admin_pos = self.login("ADMIN", "POS")
        admin_office = self.login("ADMIN", "Office")
        cook = Employee.objects.get(role="COOK")
        body = {"table_id": self.table.pk}
        self.assertEqual(self.post(admin_office, "/api/orders/", body).status_code, 403)
        self.assertEqual(self.post(admin_pos, "/api/orders/", body).status_code, 400)
        self.assertEqual(self.post(admin_pos, "/api/orders/", body | {"responsible_id": cook.pk}).status_code, 400)
        order = self.successful(admin_pos, "/api/orders/", body | {"responsible_id": self.waiter.pk}, status=201)
        other_pin = "0456"
        lookup, transformed = pin_hashes(other_pin, pin_keys())
        other = Employee.objects.create(username="other", display_name="Другой официант", role="WAITER",
                                        pin_lookup=lookup, password=make_password(transformed))
        colleague = self.login("WAITER", pin=other_pin)
        self.assertEqual(self.get(colleague, "/api/auth/me/").json()["id"], other.pk)
        self.assertEqual(self.get(colleague, "/api/floor/?mine=true").json(), [])
        self.assertEqual(self.get(colleague, self.order_path(order)).status_code, 200)
        response = self.successful(colleague, self.order_path(order, "lines/"), {
            "version": order["version"], "variant_id": self.variant.pk, "quantity": 1,
            "modifiers": [{"id": self.modifier.pk, "quantity": 1}],
        }, status=201)
        self.assertEqual(response["version"], 2)
        self.assertEqual(AuditEvent.objects.get(action="LINE_ADDED").actor, other)
        self.assertEqual(SalesOrder.objects.get(pk=order["order_id"]).responsible, self.waiter)

    def test_permissions_kitchen_projection_course_and_replays(self):
        key = uuid4()
        opening = {"table_id": self.table.pk}
        self.assertEqual(self.post(self.kitchen, "/api/orders/", opening).status_code, 403)
        order = self.successful(self.pos, "/api/orders/", opening, status=201, key=key)
        self.assertEqual(self.successful(self.pos, "/api/orders/", opening, status=201, key=key), order)
        self.assertEqual(self.post(self.pos, "/api/orders/", opening).status_code, 409)
        self.assertEqual(OrderGuest.objects.filter(order_id=order["order_id"]).count(), 1)
        self.assertEqual(SalesOrder.objects.get(pk=order["order_id"]).responsible, self.waiter)

        line = self.draft(order, course=1)
        data = {"version": line["version"], "line_nos": [line["line_no"]]}
        key = uuid4()
        path = self.order_path(order, "batches/")
        batch = self.successful(self.pos, path, data, status=201, key=key)
        self.assertEqual(self.successful(self.pos, path, data, status=201, key=key), batch)
        self.assertEqual(self.post(self.pos, path, data | {"line_nos": [999]}, key=key).status_code, 409)
        self.assertEqual(KitchenBatch.objects.count(), 1)
        self.assertEqual(AuditEvent.objects.filter(action="BATCH_SENT").count(), 1)
        self.assertEqual(self.get(self.kitchen, self.order_path(order)).status_code, 403)
        self.assertEqual(self.get(self.kitchen, "/api/floor/").status_code, 403)
        self.assertEqual(self.get(self.pos, "/api/kitchen/batches/").status_code, 403)
        for path in ("/api/menu/", "/api/kitchen/batches/"):
            payload = self.get(self.kitchen, path)
            self.assertEqual(payload.status_code, 200)
            for name in ("price_minor", "extra_minor", "total_minor", "payment", "guest_no"):
                self.assertNotIn(name, json.dumps(payload.json()))
        path = self.order_path(order, f"lines/{line['line_no']}/ready/")
        self.assertEqual(self.post(self.kitchen, path, {"version": batch["version"]}).status_code, 409)
        admin_pos = self.login("ADMIN", "POS")
        self.assertEqual(self.post(admin_pos, path, {"version": batch["version"]}).status_code, 403)
        released = self.successful(self.pos, self.order_path(order, "courses/1/release/"),
                                   {"version": batch["version"]})
        admin_kitchen = self.login("ADMIN", "Kitchen")
        self.successful(admin_kitchen, path, {"version": released["version"]})
        self.assertEqual(self.get(self.kitchen, "/api/kitchen/batches/").json(), [])

    def test_modifiers_stock_and_payment_validation(self):
        order = self.open()
        params = {"version": order["version"], "variant_id": self.variant.pk, "quantity": 1}
        path = self.order_path(order, "lines/")
        for addition in ({}, {"modifiers": [{"id": self.modifier.pk, "quantity": 3}]},
                         {"modifiers": [{"id": self.modifier.pk + 100, "quantity": 1}]}, {"price_minor": 1}):
            self.assertEqual(self.post(self.pos, path, params | addition).status_code, 400)
        line = self.draft(order)
        path = self.order_path(order, "batches/")
        data = {"version": line["version"], "line_nos": [line["line_no"]]}
        ItemModifier.objects.filter(pk=self.modifier.pk).update(is_available=False)
        self.assertEqual(self.post(self.pos, path, data).status_code, 409)
        ItemModifier.objects.filter(pk=self.modifier.pk).update(is_available=True)
        batch = self.successful(self.pos, path, data, status=201)
        bill = self.successful(self.pos, self.order_path(order, "bill/"), {"version": batch["version"]})
        self.assertEqual(self.get(self.pos, "/api/floor/").json()[0]["status"], "BILL_REQUESTED")
        cleared = self.successful(self.pos, self.order_path(order, "bill/cancel/"), {"version": bill["version"]})
        self.assertEqual(self.get(self.pos, "/api/floor/").json()[0]["status"], "SENT")
        bill = self.successful(self.pos, self.order_path(order, "bill/"), {"version": cleared["version"]})
        ready = self.successful(self.kitchen, self.order_path(order, f"lines/{line['line_no']}/ready/"),
                                {"version": bill["version"]})
        served = self.successful(self.pos, self.order_path(order, f"lines/{line['line_no']}/serve/"),
                                 {"version": ready["version"], "target_state": "SERVED"})
        pay = {"version": served["version"], "expected_total_minor": 2800, "method": "MIXED",
               "cash_minor": 1000, "card_minor": 1800, "cash_received_minor": 1100}
        for changes, status in (
            ({"version": ready["version"]}, 409), ({"expected_total_minor": 2700}, 409),
            ({"card_minor": 1700}, 400), ({"cash_received_minor": 900}, 400), ({"method": "CASH"}, 400),
            ({"cash_minor": 1000.0}, 400),
        ):
            self.assertEqual(self.post(self.pos, self.order_path(order, "payment/"), pay | changes).status_code, status)
        self.assertFalse(Payment.objects.exists())
        self.assertFalse(IdempotentCommand.objects.filter(operation="close").exists())
        self.assertEqual(OrderLine.objects.get(order_id=order["order_id"]).state, "SERVED")


class SchemaTests(TestCase):
    def test_openapi_and_swagger_assets(self):
        client = APIClient()
        schema = client.get("/api/schema/?format=json", secure=True).json()
        self.assertEqual(schema["openapi"], "3.0.3")
        self.assertEqual(schema["components"]["securitySchemes"]["cookieAuth"]["in"], "cookie")
        payment = schema["paths"]["/api/orders/{order_id}/payment/"]["post"]
        self.assertCountEqual(
            [
                (param["name"], param["in"], param["schema"]["type"], param["schema"].get("format"),
                 param.get("required", False))
                for param in payment["parameters"]
            ],
            [
                ("order_id", "path", "integer", None, True),
                ("X-CSRFToken", "header", "string", None, True),
                ("Idempotency-Key", "header", "string", "uuid", True),
                ("X-RestoFlow-Command-Context", "header", "string", None, False),
            ],
        )
        self.assertIn("409", payment["responses"])
        docs = client.get("/docs/", secure=True)
        self.assertEqual(docs.status_code, 200)
        self.assertContains(docs, "/api/schema/")
        self.assertContains(docs, "/api/auth/csrf/")
        path = "/static/drf_spectacular_sidecar/swagger-ui-dist/"
        for file in ("swagger-ui.css", "swagger-ui-bundle.js", "swagger-ui-standalone-preset.js", "favicon-32x32.png"):
            self.assertContains(docs, path + file)
            response = client.get(path + file, secure=True)
            self.assertEqual(response.status_code, 200)
            response.close()
        self.assertEqual(client.get(path + "other.js", secure=True).status_code, 404)
