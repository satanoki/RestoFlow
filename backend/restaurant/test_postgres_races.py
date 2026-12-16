import os
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from statistics import median
from threading import Event, local
from time import monotonic, perf_counter
from unittest.mock import patch
from uuid import uuid4

from django.db import connection, connections
from django.test import TransactionTestCase, tag
from django.utils import timezone
from rest_framework.test import APIClient

from . import dal, report_service
from .models import (
    AuditEvent,
    DiningTable,
    Employee,
    IdempotentCommand,
    KitchenBatch,
    MenuCategory,
    MenuItem,
    MenuVariant,
    OrderGuest,
    OrderLine,
    Payment,
    SalesOrder,
)
from .test_api import TEST_ENV

BACKEND = "restaurant.access.PinBackend"


class PostgreSQLOrderFixture(TransactionTestCase):
    def setUp(self):
        self.actors = [
            Employee.objects.create(username=f"race-waiter-{index}", display_name=f"Waiter {index}", role="WAITER",
                                    pin_lookup=hex(index)[2:].rjust(64, "0"), password="!")
            for index in (1, 2)
        ]
        category = MenuCategory.objects.create(name="Race category", sort_order=0)
        item = MenuItem.objects.create(category=category, name="Race dish", is_available=True)
        self.variant = MenuVariant.objects.create(item=item, name="Стандартный", price_minor=1200, is_available=True)

    def table(self, index):
        return DiningTable.objects.create(label=str(index + 1), grid_col=index % 3, grid_row=index // 3)

    def order(self, table, stage="open"):
        now = timezone.now()
        order = SalesOrder.objects.create(
            channel="DINE_IN", table=table, responsible=self.actors[0], responsible_name=self.actors[0].display_name,
            created_by=self.actors[0], state="OPEN", bill_requested_at=now if stage == "served" else None,
        )
        OrderGuest.objects.create(order=order, guest_no=1)
        if stage == "served":
            KitchenBatch.objects.create(order=order, batch_no=1, sent_by=self.actors[0], sent_at=now)
        if stage != "open":
            OrderLine.objects.create(
                order=order, line_no=1, guest_no=1, variant=self.variant, item_name=self.variant.item.name,
                variant_name=self.variant.name, base_price_minor=1200, quantity=1,
                state="SERVED" if stage == "served" else "DRAFT",
                **({"batch_no": 1, "course_released_at": now, "ready_at": now, "served_at": now}
                   if stage == "served" else {}),
            )
        return order

    def client_as(self, actor, module="Waiter"):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(actor, backend=BACKEND)
        session = client.session
        session.update({"auth_version": actor.auth_version, "work_module": module})
        session.save()
        csrf = client.get("/api/auth/csrf/", secure=True).json()["csrf_token"]
        client.credentials(HTTP_X_CSRFTOKEN=csrf, HTTP_REFERER="https://testserver/")
        return client

    def command(self, client, path, body, key):
        return client.post(path, body, format="json", secure=True, HTTP_IDEMPOTENCY_KEY=str(key))

    def expect(self, response, status):
        self.assertEqual(response.status_code, status, response.data)
        return response.json()

    def payment(self):
        return {"version": 1, "method": "MIXED", "expected_total_minor": 1200,
                "cash_minor": 500, "card_minor": 700, "cash_received_minor": 800}


@tag("postgres_race")
class PostgreSQLRaceTests(PostgreSQLOrderFixture):
    def setUp(self):
        super().setUp()
        self.assertEqual(connection.vendor, "postgresql")
        self.repeats = int(os.environ.get("RESTOFLOW_RACE_REPEATS", "1"))
        self.assertIn(self.repeats, range(1, 21))
        self.timings = []

    def run_race(self, lock_name, clients, path, bodies, keys, *, second_path=None, delete_first=False,
                 patch_slots=(), put_slots=()):
        first_locked = Event()
        second_entered = Event()
        release = Event()
        worker = local()
        pids = {}
        real_lock = getattr(dal, lock_name)

        def lock(*args, **kwargs):
            slot = worker.slot
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '8s'")
                cursor.execute("SET LOCAL statement_timeout = '10s'")
                cursor.execute("SELECT pg_backend_pid()")
                pids[slot] = cursor.fetchone()[0]
            if slot == 1:
                second_entered.set()
            result = real_lock(*args, **kwargs)
            if slot == 0:
                first_locked.set()
                if not release.wait(7):
                    raise TimeoutError("Coordinator did not release first PostgreSQL lock.")
            return result

        def request(slot):
            worker.slot = slot
            started = perf_counter()
            try:
                request_path = second_path if slot == 1 and second_path is not None else path
                if slot in patch_slots:
                    response = clients[slot].patch(request_path, bodies[slot], format="json", secure=True,
                                                   HTTP_IDEMPOTENCY_KEY=str(keys[slot]))
                elif slot in put_slots:
                    response = clients[slot].put(request_path, bodies[slot], format="json", secure=True,
                                                  HTTP_IDEMPOTENCY_KEY=str(keys[slot]))
                elif delete_first and slot == 0:
                    response = clients[slot].delete(request_path, secure=True, HTTP_IDEMPOTENCY_KEY=str(keys[slot]))
                else:
                    response = self.command(clients[slot], request_path, bodies[slot], keys[slot])
                return response, (perf_counter() - started) * 1000
            finally:
                connections.close_all()

        executor = ThreadPoolExecutor(max_workers=2)
        try:
            with patch.object(dal, lock_name, side_effect=lock):
                first = executor.submit(request, 0)
                try:
                    self.assertTrue(first_locked.wait(4), "First request did not acquire the target lock")
                    second = executor.submit(request, 1)
                    self.assertTrue(second_entered.wait(3), "Second request did not reach the lock")
                    self.assertNotEqual(pids[0], pids[1])
                    self.assert_blocked_by(pids[1], pids[0])
                finally:
                    release.set()
                result = [first.result(timeout=11), second.result(timeout=11)]
        finally:
            release.set()
            executor.shutdown(wait=False, cancel_futures=True)
        self.timings.extend(milliseconds for _, milliseconds in result)
        return [response for response, _ in result]

    def assert_blocked_by(self, waiting_pid, holding_pid):
        deadline = monotonic() + 2
        tick = Event()
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid()")
            self.assertNotIn(cursor.fetchone()[0], (waiting_pid, holding_pid))
            while monotonic() < deadline:
                cursor.execute("SELECT pg_blocking_pids(%s)", [waiting_pid])
                if holding_pid in cursor.fetchone()[0]:
                    return
                tick.wait(0.01)
        self.fail("PostgreSQL did not confirm the expected blocking relationship.")

    def record_measurement(self, name):
        if self.repeats > 1:
            values = sorted(self.timings)
            p95 = values[ceil(len(values) * 0.95) - 1]
            print(f"RACE {name}: pairs={self.repeats} requests={len(values)} "
                  f"p50_ms={median(values):.2f} p95_ms={p95:.2f} max_ms={values[-1]:.2f}", flush=True)

    def assert_one_command(self, order, operation, action, actor):
        self.assertEqual(IdempotentCommand.objects.filter(order=order, operation=operation).count(), 1)
        event = AuditEvent.objects.get(order=order, action=action)
        self.assertEqual(event.actor_id, actor.pk)

    def test_two_employees_open_the_same_table(self):
        for index in range(self.repeats):
            with self.subTest(iteration=index):
                table = self.table(index)
                body = {"table_id": table.pk}
                responses = self.run_race("lock_tables", [self.client_as(actor) for actor in self.actors],
                                          "/api/orders/", [body, body], [uuid4(), uuid4()])
                receipt = self.expect(responses[0], 201)
                self.expect(responses[1], 409)
                order = SalesOrder.objects.get(table=table)
                self.assertEqual((order.pk, order.responsible_id, order.version, order.state),
                                 (receipt["order_id"], self.actors[0].pk, 1, "OPEN"))
                self.assertEqual(list(OrderGuest.objects.filter(order=order).values_list("guest_no", flat=True)), [1])
                self.assert_one_command(order, "open_table", "ORDER_OPENED", self.actors[0])
        self.record_measurement("open")

    def test_two_changes_with_the_same_expected_version(self):
        for index in range(self.repeats):
            with self.subTest(iteration=index):
                order = self.order(self.table(index))
                clients = [self.client_as(actor) for actor in self.actors]
                path = f"/api/orders/{order.pk}/lines/"
                body = {"version": 1, "variant_id": self.variant.pk, "quantity": 1}
                bodies = [body | {"comment": "first"}, body | {"comment": "second"}]
                keys = [uuid4(), uuid4()]
                responses = self.run_race("lock_order", clients, path, bodies, keys)
                accepted = self.expect(responses[0], 201)
                self.expect(responses[1], 409)
                order.refresh_from_db()
                self.assertEqual(order.version, accepted["version"])
                self.assertEqual(list(dal.order_lines(order.pk).values_list("comment", flat=True)), ["first"])
                self.assert_one_command(order, "add_line", "LINE_ADDED", self.actors[0])
                self.expect(self.command(clients[1], path, bodies[1] | {"version": order.version}, keys[1]), 201)
                order.refresh_from_db()
                self.assertEqual(order.version, 3)
                self.assertEqual(order.responsible_id, self.actors[0].pk)
                self.assertEqual(list(dal.order_lines(order.pk).values_list("comment", flat=True)), ["first", "second"])
                self.assertEqual(IdempotentCommand.objects.filter(order=order, operation="add_line").count(), 2)
                self.assertEqual(AuditEvent.objects.filter(order=order, action="LINE_ADDED").count(), 2)
        self.record_measurement("change")

    def test_move_and_open_compete_for_one_free_table(self):
        source, target = self.table(0), self.table(1)
        order = self.order(source, "draft")
        clients = [self.client_as(actor) for actor in self.actors]
        move = f"/api/orders/{order.pk}/move/"
        responses = self.run_race("lock_tables", clients, move,
                                  [{"version": 1, "table_id": target.pk}, {"table_id": target.pk}],
                                  [uuid4(), uuid4()], second_path="/api/orders/")
        self.assertEqual(self.expect(responses[0], 200)["version"], 2)
        self.expect(responses[1], 409)
        order.refresh_from_db()
        self.assertEqual((order.table_id, order.responsible_id), (target.pk, self.actors[0].pk))
        self.assertFalse(SalesOrder.objects.filter(table=source, state="OPEN").exists())
        self.assertEqual(SalesOrder.objects.filter(table=target, state="OPEN").count(), 1)
        self.assertEqual(OrderLine.objects.get(order=order).state, "DRAFT")
        self.assert_one_command(order, "move_order", "ORDER_MOVED", self.actors[0])

    def test_concurrent_guest_additions_observe_the_expected_version(self):
        order = self.order(self.table(0))
        path = f"/api/orders/{order.pk}/guests/"
        clients = [self.client_as(actor) for actor in self.actors]
        keys = [uuid4(), uuid4()]
        responses = self.run_race("lock_order", clients, path, [{"version": 1}] * 2, keys)
        self.assertEqual(self.expect(responses[0], 201)["guest_no"], 2)
        self.expect(responses[1], 409)
        self.assert_one_command(order, "add_guest", "GUEST_ADDED", self.actors[0])
        retry = self.command(clients[1], path, {"version": 2}, keys[1])
        self.assertEqual(self.expect(retry, 201)["guest_no"], 3)
        self.assertEqual(list(OrderGuest.objects.filter(order=order).order_by("guest_no")
                              .values_list("guest_no", flat=True)), [1, 2, 3])

    def send_race(self, same_key):
        for index in range(self.repeats):
            with self.subTest(iteration=index):
                order = self.order(self.table(index), "draft")
                actor = self.actors[0]
                clients = [self.client_as(actor), self.client_as(actor if same_key else self.actors[1])]
                body = {"version": 1, "line_nos": [1]}
                key = uuid4()
                responses = self.run_race("lock_command" if same_key else "lock_order", clients,
                                          f"/api/orders/{order.pk}/batches/", [body, body],
                                          [key, key if same_key else uuid4()])
                receipt = self.expect(responses[0], 201)
                if same_key:
                    self.assertEqual(self.expect(responses[1], 201), receipt)
                else:
                    self.expect(responses[1], 409)
                batch = KitchenBatch.objects.get(order=order)
                line = dal.get_line(order.pk, 1)
                order.refresh_from_db()
                self.assertEqual((batch.batch_no, line.batch_no, line.state, order.version),
                                 (receipt["batch_no"], receipt["batch_no"], "QUEUED", 2))
                self.assert_one_command(order, "send_batch", "BATCH_SENT", actor)
        self.record_measurement("send_same_uuid" if same_key else "send_distinct_uuid")

    def test_send_with_the_same_uuid(self):
        self.send_race(same_key=True)

    def test_send_with_distinct_uuids(self):
        self.send_race(same_key=False)

    def payment_race(self, same_key):
        for index in range(self.repeats):
            with self.subTest(iteration=index):
                order = self.order(self.table(index), "served")
                actor = self.actors[0]
                clients = [self.client_as(actor), self.client_as(actor if same_key else self.actors[1])]
                key = uuid4()
                body = self.payment()
                responses = self.run_race("lock_command" if same_key else "lock_order", clients,
                                          f"/api/orders/{order.pk}/payment/", [body, body],
                                          [key, key if same_key else uuid4()])
                receipt = self.expect(responses[0], 200)
                if same_key:
                    self.assertEqual(self.expect(responses[1], 200), receipt)
                else:
                    self.expect(responses[1], 409)
                payment = Payment.objects.get(order=order)
                order.refresh_from_db()
                self.assertEqual((payment.method, payment.cash_minor, payment.card_minor, payment.received_by_id),
                                 ("MIXED", 500, 700, actor.pk))
                self.assertEqual((receipt["change_minor"], order.closed_total_minor, order.state, order.version),
                                 (300, 1200, "CLOSED", 2))
                self.assertFalse(SalesOrder.objects.filter(table=order.table, state="OPEN").exists())
                self.assert_one_command(order, "close", "ORDER_CLOSED", actor)
        self.record_measurement("payment_same_uuid" if same_key else "payment_distinct_uuid")

    def test_payment_with_the_same_uuid(self):
        self.payment_race(same_key=True)

    def test_payment_with_distinct_uuids(self):
        self.payment_race(same_key=False)

    def admin_client(self, module):
        admin = self.actors[1]
        admin.role = "ADMIN"
        admin.save(update_fields=["role"])
        return self.client_as(admin, module)

    def test_stop_and_send_in_both_lock_orders(self):
        waiter = self.client_as(self.actors[0])
        kitchen = self.admin_client("Kitchen")
        stop = f"/api/menu/variants/{self.variant.pk}/availability/"
        for index in range(2):
            order = self.order(self.table(index), "draft")
            send = f"/api/orders/{order.pk}/batches/"
            requests = [(waiter, send, {"version": 1, "line_nos": [1]}), (kitchen, stop, {"is_available": False})]
            if index:
                self.expect(self.command(kitchen, stop, {"is_available": True}, uuid4()), 200)
                requests.reverse()
            clients, paths, bodies = zip(*requests)
            responses = self.run_race("lock_menu_items", clients, paths[0], bodies, [uuid4(), uuid4()],
                                      second_path=paths[1])
            self.assertEqual([r.status_code for r in responses], [200, 409] if index else [201, 200])
            self.assertEqual(OrderLine.objects.get(order=order).state, "DRAFT" if index else "QUEUED")
            self.assertEqual(KitchenBatch.objects.filter(order=order).count(), 0 if index else 1)

    def test_archive_before_add(self):
        order = self.order(self.table(0))
        data = {"version": 1, "variant_id": self.variant.pk, "quantity": 1}
        responses = self.run_race("lock_menu_items", [self.admin_client("Office"), self.client_as(self.actors[0])],
                                  f"/api/menu/items/{self.variant.item_id}/", [None, data], [uuid4(), uuid4()],
                                  second_path=f"/api/orders/{order.pk}/lines/", delete_first=True)
        self.expect(responses[0], 200)
        self.expect(responses[1], 400)
        self.assertFalse(OrderLine.objects.exists())

    def test_batch_ready_against_single_ready(self):
        order = self.order(self.table(0), "draft")
        root = f"/api/orders/{order.pk}/"
        body = {"version": 1, "line_nos": [1]}
        batch = self.expect(self.command(self.client_as(self.actors[0]), root + "batches/", body, uuid4()), 201)
        clients = [self.admin_client("Kitchen"), self.admin_client("Kitchen")]
        version = {"version": batch["version"]}
        responses = self.run_race("lock_order", clients, root + "batches/1/ready/",
                                  [dict(version, line_nos=[1]), version], [uuid4(), uuid4()],
                                  second_path=root + "lines/1/ready/")
        self.expect(responses[0], 200)
        self.expect(responses[1], 409)
        self.assertEqual(OrderLine.objects.get().state, "READY")
        self.assert_one_command(order, "batch_ready", "BATCH_READY", self.actors[1])


    @patch.dict(os.environ, TEST_ENV)
    def test_staff_duplicate_pin(self):
        clients = [self.admin_client("Office"), self.admin_client("Office")]
        body = {"display_name": "Новый", "role": "COOK", "pin": "0037"}
        responses = self.run_race("lock_employee_changes", clients, "/api/employees/",
                                  [body, dict(body, display_name="Другой")], [uuid4(), uuid4()])
        self.expect(responses[0], 201)
        self.expect(responses[1], 409)
        self.assertEqual(Employee.objects.filter(role="COOK").count(), 1)
        self.assertEqual(AuditEvent.objects.filter(action="EMPLOYEE_CREATED").count(), 1)

    def test_staff_last_admin(self):
        first, second = self.actors
        first.role = "ADMIN"
        first.save()
        clients = [self.client_as(first, "Office"), self.admin_client("Office")]
        responses = self.run_race("lock_employee_changes", clients, f"/api/employees/{first.pk}/",
                                  [{"role": "COOK"}, {"is_active": False}], [uuid4(), uuid4()],
                                  second_path=f"/api/employees/{second.pk}/", patch_slots=(0, 1))
        self.expect(responses[0], 200)
        self.expect(responses[1], 409)
        self.assertEqual(Employee.objects.get(is_active=True, role="ADMIN").pk, second.pk)

    def test_conditional_menu_writers_compare_after_lock(self):
        first = self.actors[0]
        first.role = "ADMIN"
        first.save(update_fields=["role"])
        clients = [self.client_as(first, "Office"), self.admin_client("Office")]
        catalog = self.expect(clients[0].get("/api/menu/", secure=True), 200)
        variant = catalog[0]["items"][0]["variants"][0]
        original = {"name": variant["name"], "price_minor": variant["price_minor"]}
        responses = self.run_race("lock_menu_items", clients, f"/api/menu/variants/{variant['id']}/", [
            dict(original, expected=original, name="Другое название"),
            dict(original, expected=original, price_minor=1600),
        ], [uuid4(), uuid4()], put_slots=(0, 1))
        self.expect(responses[0], 200)
        self.expect(responses[1], 409)
        self.variant.refresh_from_db()
        self.assertEqual((self.variant.name, self.variant.price_minor), ("Другое название", original["price_minor"]))
        self.assertEqual(AuditEvent.objects.count(), 1)
        self.assertEqual(IdempotentCommand.objects.count(), 1)

    def test_conditional_staff_writers_compare_after_lock(self):
        first = self.actors[0]
        first.role = "ADMIN"
        first.save(update_fields=["role"])
        clients = [self.client_as(first, "Office"), self.admin_client("Office")]
        account = Employee.objects.create(username="staff-race-target", display_name="Сотрудник", role="WAITER",
                                          pin_lookup="b" * 64, password="!")
        path = f"/api/employees/{account.pk}/"
        original = self.expect(clients[0].get(path, secure=True), 200)["display_name"]
        responses = self.run_race("lock_employee_changes", clients, path, [
            {"display_name": "Первое имя", "expected": {"display_name": original}},
            {"display_name": "Второе имя", "expected": {"display_name": original}},
        ], [uuid4(), uuid4()], patch_slots=(0, 1))
        self.expect(responses[0], 200)
        self.expect(responses[1], 409)
        account.refresh_from_db()
        self.assertEqual(account.display_name, "Первое имя")
        self.assertEqual(AuditEvent.objects.count(), 1)
        self.assertEqual(IdempotentCommand.objects.count(), 1)

    def test_staff_open_before_disable(self):
        waiter = self.actors[0]
        clients = [self.client_as(waiter), self.admin_client("Office")]
        responses = self.run_race("lock_employee", clients, "/api/orders/",
                                  [{"table_id": self.table(0).pk}, {"is_active": False}], [uuid4(), uuid4()],
                                  second_path=f"/api/employees/{waiter.pk}/", patch_slots=(1,))
        self.expect(responses[0], 201)
        self.expect(responses[1], 409)
        self.assertTrue(Employee.objects.get(pk=waiter.pk).is_active)

    def test_staff_change_before_assignment(self):
        order = self.order(self.table(0))
        candidate = Employee.objects.create(username="candidate", display_name="Новый", role="WAITER",
                                            pin_lookup="a" * 64, password="!")
        clients = [self.admin_client("Office"), self.admin_client("POS")]
        responses = self.run_race("lock_employee", clients, f"/api/employees/{candidate.pk}/",
                                  [{"role": "COOK"}, {"version": 1, "responsible_id": candidate.pk}],
                                  [uuid4(), uuid4()], second_path=f"/api/orders/{order.pk}/responsible/",
                                  patch_slots=(0,))
        self.expect(responses[0], 200)
        self.expect(responses[1], 400)
        order.refresh_from_db()
        self.assertEqual(order.responsible_id, self.actors[0].pk)

    def test_report_during_close(self):
        order = self.order(self.table(0), "served")
        waiter = self.client_as(self.actors[0])
        office = self.admin_client("Office")
        original = report_service.group_modifiers

        def pay():
            try:
                return self.command(waiter, f"/api/orders/{order.pk}/payment/", self.payment(), uuid4())
            finally:
                connections.close_all()

        def during_report(ids):
            if hook.call_count == 1:
                with connection.cursor() as cursor:
                    cursor.execute("SHOW transaction_isolation")
                    self.assertEqual(cursor.fetchone()[0], "repeatable read")
                    cursor.execute("SHOW transaction_read_only")
                    self.assertEqual(cursor.fetchone()[0], "on")
                self.expect(pool.submit(pay).result(timeout=8), 200)
            return original(ids)

        with (
            ThreadPoolExecutor(max_workers=1) as pool,
            patch.object(report_service, "group_modifiers", side_effect=during_report) as hook,
        ):
            first = self.expect(office.get("/api/reports/sales/", secure=True), 200)
        self.assertEqual((first["sales"], first["guests"], first["dishes"], first["discount_minor"]), (0, 0, [], 0))
        second = self.expect(office.get("/api/reports/sales/", secure=True), 200)
        self.assertEqual((second["sales"], second["guests"], second["revenue_minor"]), (1, 1, 1200))
        self.assertEqual(second["dishes"][0]["quantity"], 1)


class PostgreSQLRollbackTests(PostgreSQLOrderFixture):
    def test_failure_after_payment_and_audit_rolls_back_until_same_uuid_is_retried(self):
        order = self.order(self.table(0), "served")
        client = self.client_as(self.actors[0])
        path = f"/api/orders/{order.pk}/payment/"
        body, key = self.payment(), uuid4()

        def fail_receipt(**fields):
            self.assertTrue(Payment.objects.filter(order=order).exists())
            self.assertTrue(AuditEvent.objects.filter(order=order, action="ORDER_CLOSED").exists())
            self.assertEqual(SalesOrder.objects.get(pk=order.pk).state, "CLOSED")
            raise RuntimeError("Injected receipt failure")

        with (
            patch.object(IdempotentCommand.objects, "create", side_effect=fail_receipt),
            self.assertRaisesMessage(RuntimeError, "Injected receipt failure"),
        ):
            self.command(client, path, body, key)
        with connection.Database.connect(**connection.get_connection_params()) as observer, observer.cursor() as cursor:
            cursor.execute(
                "SELECT state, version, closed_at, closed_total_minor, bill_requested_at, table_id, "
                "(SELECT count(*) FROM payment WHERE order_id = sales_order.id), "
                "(SELECT count(*) FROM audit_event WHERE order_id = sales_order.id), "
                "(SELECT count(*) FROM idempotent_command WHERE order_id = sales_order.id) "
                "FROM sales_order WHERE id = %s",
                [order.pk],
            )
            self.assertEqual(cursor.fetchone(), ("OPEN", 1, None, None, order.bill_requested_at, order.table_id, 0, 0, 0))
        closed = self.expect(self.command(client, path, body, key), 200)
        self.assertEqual(self.expect(self.command(client, path, body, key), 200), closed)
        order.refresh_from_db()
        self.assertEqual((order.state, order.version), ("CLOSED", 2))
        self.assertEqual(Payment.objects.filter(order=order).count(), 1)
        self.assertEqual(AuditEvent.objects.filter(order=order, action="ORDER_CLOSED").count(), 1)
        self.assertEqual(IdempotentCommand.objects.filter(order=order, request_key=key).count(), 1)
