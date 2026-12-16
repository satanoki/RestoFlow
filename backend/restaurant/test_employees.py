import json
from unittest.mock import patch
from uuid import uuid4

from django.views.debug import get_exception_reporter_class

from .access import pin_hashes, pin_keys
from .models import AuditEvent, Employee, IdempotentCommand
from .test_api import APIBase


class StaffTests(APIBase):
    path = "/api/employees/"

    def setUp(self):
        super().setUp()
        self.office = self.login("ADMIN", "Office")

    def edit(self, pk, data, status=200, *, key=None):
        response = self.office.patch(f"{self.path}{pk}/", data, format="json", secure=True,
                                     HTTP_X_CSRFTOKEN=self.csrf(self.office), HTTP_REFERER="https://testserver/",
                                     HTTP_IDEMPOTENCY_KEY=str(key or uuid4()))
        self.assertEqual(response.status_code, status, response.data)
        return response.json()

    def test_conditional_staff_edit_preserves_receipt_and_rejects_sensitive_fields(self):
        pk = self.waiter.pk
        expected = {"display_name": self.waiter.display_name}
        data = {"display_name": "Новое имя", "expected": expected}
        self.edit(pk, dict(data, expected={}), 400)
        self.edit(pk, dict(data, expected={**expected, "role": "WAITER"}), 400)
        self.edit(pk, dict(data, expected={**expected, "pin": "0037"}), 400)
        self.edit(pk, {"is_active": False, "expected": {"is_active": 1}}, 400)
        self.edit(pk, {"role": "COOK", "expected": {"role": "WAITER"}})
        key = uuid4()
        receipt = self.edit(pk, data, key=key)
        self.edit(pk, data, 409)
        self.assertEqual(self.edit(pk, data, key=key), receipt)
        self.edit(pk, dict(data, expected={"display_name": "Новое имя"}), 409, key=key)
        self.waiter.refresh_from_db()
        self.assertEqual((self.waiter.role, self.waiter.display_name), ("COOK", "Новое имя"))
        self.assertEqual(AuditEvent.objects.count(), 2)
        self.assertEqual(IdempotentCommand.objects.count(), 2)

    def test_create_replay_and_privacy(self):
        data = {"display_name": "Сотрудник", "pin": "0081", "role": "COOK"}
        key = uuid4()
        result = self.successful(self.office, self.path, data, 201, key=key)
        self.assertEqual(self.successful(self.office, self.path, data, 201, key=key), result)
        self.successful(self.office, self.path, dict(data, pin="0091"), 409, key=key)
        self.successful(self.office, self.path, data, 409)
        account = Employee.objects.get(pk=result["id"])
        self.login("COOK", pin=data["pin"])
        detail = self.get(self.office, f"{self.path}{account.pk}/").json()
        self.assertEqual(set(detail), {"id", "display_name", "role", "is_active"})
        audit = AuditEvent.objects.get()
        for value in (detail, self.get(self.office, self.path).json(), audit.after_state, audit.before_state,
                      IdempotentCommand.objects.get().receipt):
            for secret in (account.password, account.pin_lookup, data["pin"], account.username):
                self.assertNotIn(secret, json.dumps(value))
        for role, module in (("ADMIN", "POS"), ("ADMIN", "Kitchen"), ("WAITER", "Waiter"), ("COOK", "Kitchen")):
            client = self.login(role, module)
            self.assertEqual(self.get(client, self.path).status_code, 403)
            self.successful(client, self.path, data, 403, key=key)
            self.successful(client, f"{self.path}{account.pk}/pin/", {"pin": data["pin"]}, 403)

    def test_pin_validation_revocation_and_reactivation(self):
        pk = self.waiter.pk
        path = f"{self.path}{pk}/pin/"
        for value in ("123", "１２３４", "1234 ", 1234, None):
            error = self.successful(self.office, path, {"pin": value}, 400)
            self.assertNotIn(str(value), str(error))
        old = self.login("WAITER")
        self.successful(self.office, path, {"pin": "0092"})
        self.assertEqual(self.get(old, "/api/auth/me/").status_code, 401)
        waiter = self.login("WAITER", pin="0092")
        self.edit(pk, {"role": "COOK", "display_name": "Другой"})
        self.assertEqual(self.get(waiter, "/api/auth/me/").status_code, 401)
        cook = self.login("COOK", pin="0092")
        self.edit(pk, {"is_active": False})
        self.assertEqual(self.get(cook, "/api/auth/me/").status_code, 401)
        self.edit(pk, {"is_active": True})
        self.assertEqual(self.get(cook, "/api/auth/me/").status_code, 401)
        self.login("COOK", pin="0092")
        self.assertEqual(Employee.objects.get(pk=pk).auth_version, 5)

    def test_last_admin_and_responsible_waiter(self):
        admin = Employee.objects.get(role="ADMIN")
        self.edit(admin.pk, {"is_active": False}, 409)
        self.edit(admin.pk, {"role": "COOK"}, 409)
        self.successful(self.login("WAITER"), "/api/orders/", {"table_id": self.table.pk}, 201)
        self.edit(self.waiter.pk, {"role": "ADMIN"}, 409)
        self.edit(self.waiter.pk, {"is_active": False}, 409)
        self.assertFalse(AuditEvent.objects.filter(subject_type="employee").exists())

    def test_sensitive_failure_is_redacted_and_atomic(self):
        self.office.raise_request_exception = False
        pin = "0099"
        secrets = (pin, *pin_hashes(pin, pin_keys()), "private-marker")
        with (
            patch.object(AuditEvent.objects, "create", side_effect=ValueError(" ".join(secrets))),
            self.assertLogs("django.request", "ERROR") as logged,
        ):
            response = self.post(self.office, self.path, {"display_name": "Ошибка", "role": "COOK", "pin": pin})
        self.assertEqual(response.status_code, 500)
        self.assertIsNone(response.exc_info[1].__context__)
        request = response.wsgi_request
        report = get_exception_reporter_class(request)(request, *response.exc_info, is_email=True)
        for output in (str(logged.output), response.content.decode(), report.get_traceback_text(),
                       report.get_traceback_html()):
            self.assertFalse(any(value in output for value in secrets), "Staff credentials reached diagnostics")
        self.assertFalse(Employee.objects.filter(display_name="Ошибка").exists())
        self.assertFalse(IdempotentCommand.objects.exists())

    def test_stale_reset_key_and_changed_access(self):
        path = f"{self.path}{self.waiter.pk}/pin/"
        key = uuid4()
        self.successful(self.office, path, {"pin": "0027"}, key=key)
        self.successful(self.office, path, {"pin": "0027"}, key=key)
        self.successful(self.office, path, {"pin": "0028"})
        self.successful(self.office, path, {"pin": "0027"}, 409, key=key)
        self.assertEqual(AuditEvent.objects.filter(action="EMPLOYEE_PIN_RESET").count(), 2)
        Employee.objects.filter(role="ADMIN").update(auth_version=2)
        self.successful(self.office, path, {"pin": "0027"}, 401, key=key)

    def test_pos_waiters_only_active_and_admin_pos(self):
        path = "/api/pos/waiters/"
        admin = self.login("ADMIN", "POS")
        self.assertEqual(self.get(admin, "/api/employees/").status_code, 403)
        self.assertEqual(self.get(admin, f"/api/employees/{self.waiter.pk}/").status_code, 403)
        for client in (self.office, self.login("ADMIN", "Kitchen"), self.login("WAITER", "POS"),
                       self.login("WAITER"), self.login("COOK")):
            self.assertEqual(self.get(client, path).status_code, 403)
        self.assertEqual(self.get(self.client, path).status_code, 401)
        self.assertEqual(self.get(admin, path).json(), [
            {"id": self.waiter.pk, "display_name": self.waiter.display_name},
        ])
        self.edit(self.waiter.pk, {"is_active": False})
        self.assertEqual(self.get(admin, path).json(), [])
        self.successful(admin, "/api/orders/", {"table_id": self.table.pk, "responsible_id": self.waiter.pk}, 400)
        self.edit(self.waiter.pk, {"is_active": True, "role": "COOK"})
        self.assertEqual(self.get(admin, path).json(), [])
