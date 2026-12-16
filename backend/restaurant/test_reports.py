from datetime import date, datetime, timedelta, timezone
from typing import ClassVar
from unittest.mock import patch

from django.test import SimpleTestCase

from .models import (
    ItemModifier,
    ItemModifierGroup,
    KitchenBatch,
    LineModifier,
    MenuVariant,
    OrderGuest,
    OrderLine,
    Payment,
    SalesOrder,
)
from .report_service import period_dates, rounded_ratio
from .test_postgres_races import PostgreSQLOrderFixture


class PeriodTests(SimpleTestCase):
    @patch("restaurant.report_service.timezone.localdate", return_value=date(2024, 2, 29))
    def test_calendar_and_rounding(self, today):
        self.assertEqual(period_dates("month"), (date(2024, 2, 1), today.return_value))
        self.assertEqual(period_dates("week"), (date(2024, 2, 26), date(2024, 3, 3)))
        self.assertEqual(period_dates("yesterday"), (date(2024, 2, 28),) * 2)
        self.assertEqual(rounded_ratio(2**64 + 1, 2), 2**63 + 1)
        self.assertEqual(rounded_ratio(0, 0), 0)


class ReportFixture(PostgreSQLOrderFixture):
    url = "/api/reports/sales/"
    filters: ClassVar[dict[str, str]] = {"start": "2026-12-01", "end": "2026-12-01"}

    def setUp(self):
        super().setUp()
        self.waiter, admin = self.actors
        admin.role = "ADMIN"
        admin.save()
        self.office = self.client_as(admin, "Office")
        self.start = datetime(2026, 11, 30, 21, tzinfo=timezone.utc)
        self.table_one = self.table(0)
        self.option = ItemModifier.objects.create(
            group=ItemModifierGroup.objects.create(variant=self.variant, name="Соусы", min_choices=0, max_choices=1),
            name="Сыр", is_available=True, extra_minor=10, max_quantity=2)
        self.second = MenuVariant.objects.create(item=self.variant.item, name="Большой", is_available=True,
                                                 price_minor=200)
        for offset in (0, 23, 24):
            self.sale(offset)

    def sale(self, hour):
        when = self.start + timedelta(hours=hour)
        zero = hour == 23
        actor = self.actors[1] if zero else self.waiter
        order = SalesOrder.objects.create(
            channel="TAKEAWAY" if zero else "DINE_IN", table=None if zero else self.table_one,
            responsible=None if zero else actor, responsible_name=None if zero else "Историческое имя",
            created_by=actor, created_at=when, closed_at=when, closed_total_minor=0 if zero else 139,
            state="CLOSED", bill_requested_at=when, discount_bp=10000 if zero else 5000)
        OrderGuest.objects.create(order=order, guest_no=1)
        OrderGuest.objects.create(order=order, guest_no=2, removed_at=when if zero else None)
        KitchenBatch.objects.create(order=order, batch_no=1, sent_by=actor, sent_at=when)
        OrderLine.objects.create(order=order, line_no=1, guest_no=1, batch_no=1, variant=self.variant,
                                 item_name="Чай", variant_name="Малый", base_price_minor=19, quantity=2,
                                 state="SERVED", course_released_at=when, ready_at=when, served_at=when)
        LineModifier.objects.create(order_id=order.pk, line_no=1, modifier=self.option, group_name="Соусы",
                                    modifier_name="Сыр", quantity=2, extra_minor=10)
        if not zero:
            OrderLine.objects.create(order=order, line_no=2, batch_no=1, variant=self.second, item_name="Чай",
                                     variant_name="Большой", base_price_minor=200, quantity=1, state="SERVED",
                                     course_released_at=when, ready_at=when, served_at=when)
            Payment.objects.create(order=order, method="MIXED", cash_minor=39, card_minor=100, amount_minor=139,
                                   cash_received_minor=50, received_by=self.actors[1], paid_at=when)
        return order


class SalesReportTests(ReportFixture):
    def test_moscow_boundaries_zero_discount_guests_and_cancellations(self):
        when = self.start
        order = SalesOrder.objects.create(channel="TAKEAWAY", created_by=self.waiter, state="CANCELLED",
                                          created_at=when, cancelled_at=when + timedelta(days=1))
        KitchenBatch.objects.create(order=order, batch_no=1, sent_by=self.waiter, sent_at=when)
        for number in (1, 2, 3):
            OrderLine.objects.create(order=order, line_no=number, variant=self.variant, item_name="Чай",
                                     variant_name="Малый", base_price_minor=35, quantity=2, state="CANCELLED",
                                     batch_no=None if number == 2 else 1, course_released_at=None if number == 2 else when,
                                     cancelled_at=when + timedelta(days=int(number == 3)))
        result = self.office.get(self.url, self.filters, secure=True).json()
        expected = {"revenue_minor": 139, "sales": 2, "guests": 3, "average_minor": 70, "cash_minor": 39,
                    "card_minor": 100, "discount_minor": 217, "cancelled_minor": 70}
        self.assertEqual({key: result[key] for key in expected}, expected)
        self.assertEqual(result["cash_bp"] + result["card_bp"], 10000)
        self.assertEqual(result["dishes"], [{"item_id": self.variant.item_id, "name": "Чай", "quantity": 5}])
        self.assertEqual([p["bucket"] for p in result["chart"]], ["00:00", "23:00"])
        self.assertEqual(result["employees"][0]["name"], "Историческое имя")
        self.assertEqual(result["employees"][1]["employee_id"], self.actors[1].pk)
        both = self.office.get(self.url, dict(self.filters, end="2026-12-02"), secure=True).json()
        self.assertEqual([p["revenue_minor"] for p in both["chart"]], [139, 139])
        self.assertEqual(both["cancelled_minor"], 140)

    def test_permissions_empty_dates_and_bad_filter(self):
        self.assertEqual(self.client_as(self.waiter).get(self.url, secure=True).status_code, 403)
        for query in ({"start": "2026-12-01"}, dict(self.filters, period="week"), {"period": "other"}):
            self.assertEqual(self.office.get(self.url, query, secure=True).status_code, 400)
        empty = self.office.get(self.url, {"start": "2026-11-30", "end": "2026-11-30"}, secure=True).json()
        self.assertEqual([empty[k] for k in ("sales", "average_minor", "revenue_minor")], [0, 0, 0])
