from django.utils import timezone

from .models import Employee, SalesOrder
from .test_api import APIBase


class HistoryTests(APIBase):
    def test_scoped_history_and_cancelled_documents(self):
        waiter = self.login("WAITER")
        pos = self.login("WAITER", "POS")
        office = self.login("ADMIN", "Office")
        cook = self.login("COOK")
        other = Employee.objects.create(username="other", display_name="Другой", role="WAITER",
                                        pin_lookup="f" * 64, password="!")
        orders = []
        for actor in (self.waiter, other):
            orders.append(SalesOrder.objects.create(
                channel="DINE_IN", responsible=actor, responsible_name=actor.display_name, created_by=actor,
                table=self.table, state="CANCELLED", cancelled_at=timezone.now()))
        takeaway = SalesOrder.objects.create(channel="TAKEAWAY", created_by=self.waiter, state="CANCELLED",
                                            cancelled_at=timezone.now())
        own, foreign = orders
        for client, expected in ((office, [takeaway.pk, foreign.pk, own.pk]), (pos, [takeaway.pk, own.pk]),
                                 (waiter, [own.pk])):
            self.assertEqual([o["id"] for o in self.get(client, "/api/history/").json()], expected)
        self.assertEqual(self.get(cook, "/api/history/").status_code, 403)
        self.assertEqual(self.get(waiter, f"/api/history/?order_id={foreign.pk}").json(), [])
        self.assertEqual(self.get(waiter, f"/api/history/?responsible_id={other.pk}").json(), [])
        self.assertEqual(self.get(waiter, "/api/history/?state=OPEN").status_code, 400)
        self.assertEqual(self.get(waiter, "/api/history/?start=2026-01-02&end=2026-01-01").status_code, 400)
        self.assertEqual(self.get(waiter, f"/api/history/{own.pk}/").json()["state"], "CANCELLED")
        for order in (foreign, takeaway):
            for path in (f"/api/history/{order.pk}/", f"/api/orders/{order.pk}/", f"/api/orders/{order.pk}/sale/"):
                self.assertEqual(self.get(waiter, path).status_code, 404)
        self.assertEqual(self.get(office, f"/api/orders/{own.pk}/sale/").status_code, 404)
        self.assertEqual(self.get(waiter, f"/api/orders/{own.pk}/bill/").status_code, 409)
        self.assertEqual(self.post(office, f"/api/history/{own.pk}/", {}).status_code, 405)

    def test_ticket_bill_and_reprinted_sale(self):
        waiter = self.login("WAITER")
        cook = self.login("COOK")
        order = self.successful(waiter, "/api/orders/", {"table_id": self.table.pk}, 201)
        pk = order["order_id"]
        root = f"/api/orders/{pk}/"
        self.assertEqual(self.get(waiter, "/api/history/").json(), [])
        version = order["version"]
        for guest in (1, None):
            line = self.successful(waiter, root + "lines/", {
                "version": version, "variant_id": self.variant.pk, "quantity": 1, "guest_no": guest,
                "modifiers": [{"id": self.modifier.pk, "quantity": 1}], "comment": "Внутреннее",
            }, 201)
            version = line["version"]
        batch = self.successful(waiter, root + "batches/", {"version": version, "line_nos": [1, 2]}, 201)
        path = f"/api/kitchen/batches/{pk}/1/ticket/"
        ticket = self.get(cook, path).json()
        self.assertEqual(ticket["lines"][0]["comment"], "Внутреннее")
        self.assertNotIn("minor", str(ticket))
        self.assertEqual(self.get(waiter, path).status_code, 403)
        bill = self.successful(waiter, root + "bill/", {"version": batch["version"]})
        printed = self.get(waiter, root + "bill/").json()
        self.assertEqual([s["guest_no"] for s in printed["sections"]], [1, None])
        ready = self.successful(cook, root + "batches/1/ready/", {"version": bill["version"], "line_nos": [1, 2]})
        self.assertEqual(self.get(cook, path).status_code, 404)
        version = ready["version"]
        for number in (1, 2):
            version = self.successful(waiter, root + f"lines/{number}/serve/",
                                      {"version": version, "target_state": "SERVED"})["version"]
        self.successful(waiter, root + "payment/", {"version": version, "expected_total_minor": 2400,
                        "method": "CASHLESS", "cash_minor": 0, "card_minor": 2400, "cash_received_minor": 0})
        self.variant.price_minor = 8000
        self.variant.save()
        sale = self.get(waiter, root + "sale/").json()
        self.assertEqual(printed["sections"], sale["sections"])
        for document in (printed, sale):
            self.assertNotRegex(str(document), "Внутреннее|comment|course|timer|state")
        detail = self.get(waiter, f"/api/history/{pk}/").json()
        self.assertEqual(detail["payment"]["card_minor"], 2400)
        self.assertEqual(detail["lines"][0]["base_price_minor"], 1000)
        self.assertEqual(self.get(cook, f"/api/history/{pk}/").status_code, 403)
        other = self.successful(self.login("ADMIN", "Office"), "/api/employees/",
                                {"display_name": "Коллега", "role": "WAITER", "pin": "0085"}, 201)
        colleague = self.login("WAITER", pin="0085")
        for path in (root, root + "sale/", root + "bill/", f"/api/history/{pk}/"):
            self.assertEqual(self.get(colleague, path).status_code, 404)
        self.assertEqual(self.get(colleague, f"/api/history/?order_id={pk}").json(), [])
        self.assertNotEqual(other["id"], self.waiter.pk)
