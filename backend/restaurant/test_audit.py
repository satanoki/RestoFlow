from .models import AuditEvent, Employee
from .test_api import APIBase


class AuditTests(APIBase):
    def test_filters_real_actor_and_read_only(self):
        office = self.login("ADMIN", "Office")
        admin = Employee.objects.get(role="ADMIN")
        opened = self.successful(self.login("ADMIN", "POS"), "/api/orders/",
                                 {"table_id": self.table.pk, "responsible_id": self.waiter.pk}, 201)
        pk = opened["order_id"]
        url = f"/api/audit/?actor_id={admin.pk}&order_id={pk}&subject_type=order&subject_ref={pk}&action=ORDER_OPENED"
        rows = self.get(office, url).json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["actor_id"], admin.pk)
        self.assertEqual(rows[0]["after_state"]["responsible_id"], self.waiter.pk)
        self.assertEqual(self.get(office, f"/api/audit/?actor_id={self.waiter.pk}").json(), [])
        self.assertEqual(self.post(office, "/api/audit/", {}).status_code, 405)
        for role, module in (("ADMIN", "Kitchen"), ("ADMIN", "POS"), ("WAITER", "Waiter"), ("COOK", "Kitchen")):
            self.assertEqual(self.get(self.login(role, module), url).status_code, 403)

    def test_legacy_and_nested_values_are_filtered(self):
        office = self.login("ADMIN", "Office")
        private = {"pin": "hidden", "password": "hidden", "pin_lookup": "hidden", "request_hash": "hidden"}
        for kind, fields in [
            ("employee", {"role": "WAITER", "display_name": private}),
            ("line", {"line": {**private, "quantity": 1, "modifiers": [dict(private, quantity=2)]}}),
            ("item_modifier_group", {"options": [dict(private, name="Сыр")]}),
            ("menu_item", {"variant": dict(private, name="Большой")}),
            ("unknown", {"secret": "hidden"}),
        ]:
            state = {**private, **fields}
            AuditEvent.objects.create(actor=self.waiter, action="TEST", subject_type=kind, subject_ref="1",
                                      reason="hidden" if kind == "employee" else None,
                                      before_state=state, after_state=state)
        rows = self.get(office, "/api/audit/").json()
        self.assertEqual(len(rows), 5)
        self.assertNotIn("hidden", str(rows))
        self.assertEqual(rows[-2]["after_state"]["line"]["modifiers"], [{"quantity": 2}])
