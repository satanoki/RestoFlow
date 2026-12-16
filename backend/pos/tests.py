import os
from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Category, Dish, Employee, Order, OrderEvent, Table


class DemoSeedTests(TestCase):
    def test_create_requires_password_and_repeat_preserves_existing_credentials(self):
        output = StringIO()
        with (
            patch.dict(os.environ, clear=True),
            patch("sys.stdin.isatty", return_value=False),
            self.assertRaisesMessage(CommandError, "RESTOFLOW_LEGACY_DEMO_PASSWORD"),
        ):
            call_command("seed_demo", stdout=output)
        self.assertFalse(Employee.objects.exists())

        password = uuid4().hex
        with patch.dict(os.environ, {"RESTOFLOW_LEGACY_DEMO_PASSWORD": password}):
            call_command("seed_demo", stdout=output)
        self.assertEqual(Employee.objects.count(), 3)
        admin = Employee.objects.get(username="demo_admin")
        self.assertTrue(admin.check_password(password))
        saved = admin.password

        with patch.dict(os.environ, clear=True), patch("sys.stdin.isatty", return_value=False):
            call_command("seed_demo", stdout=output)
        admin.refresh_from_db()
        self.assertEqual(admin.password, saved)
        self.assertNotIn(password, output.getvalue())


class PosTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = Employee.objects.create_user(username="admin_test", password="test-pass-123", role="admin")
        cls.waiter = Employee.objects.create_user(username="waiter_test", role="waiter")
        cls.cook = Employee.objects.create_user(username="cook_test", role="cook")
        cls.category = Category.objects.create(name="Супы")
        cls.dish = Dish.objects.create(name="Борщ", category=cls.category, price=35000)
        cls.table = Table.objects.create(number=1)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.waiter)

    def payload(self, **overrides):
        return {"table": self.table.pk, "request_id": str(uuid4()),
                "items": [{"dish": self.dish.pk, "quantity": 2, "comment": "Без сметаны"}],
                **overrides}

    def create(self, **overrides):
        result = self.client.post("/api/orders/", self.payload(**overrides), format="json")
        self.assertEqual(result.status_code, 201, result.data)
        return result.data

    def change(self, order, action, expected=200, **details):
        result = self.client.post(f"/api/orders/{order['id']}/{action}/",
                                  {"version": order["version"], **details}, format="json")
        self.assertEqual(result.status_code, expected, result.data)
        return result.data

    def test_full_lifecycle_and_report(self):
        order = self.create()
        self.assertEqual(order["total"], 70000)
        self.assertEqual(self.client.get("/api/tables/").data[0]["active_order"], order["id"])
        self.assertEqual(self.client.get("/api/report/").data["revenue"], 0)

        self.change(order, "status", 403, status="accepted")
        self.client.force_authenticate(self.cook)
        self.change(order, "status", 409, status="ready")
        for status in ("accepted", "cooking", "ready"):
            order = self.change(order, "status", status=status)

        self.client.force_authenticate(self.waiter)
        self.change(order, "edit", 409, items=self.payload()["items"])
        order = self.change(order, "status", status="served")
        self.change(order, "status", 409, status="completed")
        unpaid = order
        order = self.change(order, "payment", payment="card")
        self.assertEqual(self.client.get("/api/report/").data["sales"], 0)
        self.change(unpaid, "payment", 409, payment="cash")
        self.change(order, "payment", 409, payment="cash")
        self.change(order, "status", 409, status="cancelled")
        order = self.change(order, "status", status="completed")
        self.change(order, "status", 409, status="completed")

        day = timezone.localdate().isoformat()
        report = self.client.get("/api/report/", {"start": day, "end": day}).data
        self.assertEqual((report["revenue"], report["sales"], report["average"]), (70000, 1, 70000))
        self.assertEqual(report["popular"][0]["quantity"], 2)
        self.assertEqual(len(report["series"]), 1)
        self.assertIsNone(self.client.get("/api/tables/").data[0]["active_order"])
        self.assertEqual(OrderEvent.objects.filter(order_id=order["id"], action="payment").count(), 1)
        yesterday = (timezone.localdate() - timedelta(days=1)).isoformat()
        self.assertEqual(self.client.get("/api/report/", {"end": yesterday}).data["sales"], 0)

    def test_validation_duplicate_create_and_occupied_table(self):
        data = self.payload()
        for quantity in (0, -2, 100):
            invalid = self.payload(items=[{"dish": self.dish.pk, "quantity": quantity}])
            self.assertEqual(self.client.post("/api/orders/", invalid, format="json").status_code, 400)
        invalid = self.payload(items=[{"dish": 9999, "quantity": 1}])
        self.assertEqual(self.client.post("/api/orders/", invalid, format="json").status_code, 400)
        self.assertEqual(Order.objects.count(), 0)
        first = self.client.post("/api/orders/", data, format="json")
        again = self.client.post("/api/orders/", data, format="json")
        self.assertEqual((first.status_code, again.status_code), (201, 200))
        self.assertEqual(first.data["id"], again.data["id"])
        occupied = self.client.post("/api/orders/", self.payload(), format="json")
        self.assertEqual(occupied.status_code, 409)
        self.assertEqual(Order.objects.count(), 1)

    def test_price_snapshot_edit_search_and_cancel(self):
        order = self.create(comment="Срочный заказ")
        Dish.objects.filter(pk=self.dish.pk).update(price=47000, name="Борщ с зеленью")
        edited = self.change(order, "edit", comment="Срочный заказ",
                             items=[{"dish": self.dish.pk, "quantity": 3}])
        self.assertEqual(edited["items"][0]["name"], "Борщ")
        self.assertEqual(edited["total"], 105000)
        self.change(order, "edit", 409, items=self.payload()["items"])
        cancelled = self.change(edited, "status", status="cancelled")
        response = self.client.get("/api/orders/", {"status": "cancelled", "search": "БОРЩ",
                                                   "start": timezone.localdate().isoformat()})
        self.assertEqual(response.data["orders"][0]["id"], cancelled["id"])
        self.assertEqual(self.client.get("/api/report/").data["revenue"], 0)
        self.create()

    def test_roles_and_employee_password(self):
        self.assertEqual(self.client.get("/api/employees/").status_code, 403)
        self.assertEqual(self.client.post("/api/categories/", {"name": "Напитки"}).status_code, 403)
        self.client.force_authenticate(self.cook)
        self.assertEqual(self.client.get("/api/report/").status_code, 403)
        self.assertEqual(self.client.get("/api/tables/").status_code, 403)
        self.assertEqual(self.client.post("/api/orders/", self.payload(), format="json").status_code, 403)
        self.client.force_authenticate(self.admin)
        result = self.client.post("/api/employees/", {
            "username": "new_employee", "password": "test-created-123", "role": "cook",
        }, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        self.assertNotIn("password", result.data)
        self.assertTrue(Employee.objects.get(pk=result.data["id"]).check_password("test-created-123"))
        self.assertEqual(self.client.patch(f"/api/employees/{self.admin.pk}/",
                                         {"is_active": False}, format="json").status_code, 400)

    def test_session_requires_csrf(self):
        browser = APIClient(enforce_csrf_checks=True)
        self.assertEqual(browser.get("/api/orders/").status_code, 403)
        body = {"username": "admin_test", "password": "test-pass-123"}
        self.assertEqual(browser.post("/api/session/", body, format="json").status_code, 403)
        browser.get("/api/session/")
        token = browser.cookies["csrftoken"].value
        response = browser.post("/api/session/", body, format="json", HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["role"], "admin")
        self.assertEqual(browser.get("/api/orders/").status_code, 200)
        token = browser.cookies["csrftoken"].value
        self.assertEqual(browser.post("/api/logout/", HTTP_X_CSRFTOKEN=token).status_code, 200)
        self.assertEqual(browser.get("/api/orders/").status_code, 403)
