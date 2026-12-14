from collections import defaultdict
from types import SimpleNamespace

from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError

from .api_errors import Conflict
from .models import OrderLine
from .order_queries import MONEY_MAX, line_total, totals
from .order_service import modifier_signature, validate_selection


class MoneyTests(SimpleTestCase):
    def test_modifier_quantities_apply_to_each_ordered_item(self):
        line = SimpleNamespace(base_price_minor=500, quantity=3)
        mods = [SimpleNamespace(extra_minor=25, quantity=2), SimpleNamespace(extra_minor=50, quantity=1)]
        self.assertEqual(line_total(line, mods), 1800)

    def test_rounding_discount_and_cancelled_lines(self):
        active = SimpleNamespace(order_id=1, line_no=1, base_price_minor=201, quantity=1, state=OrderLine.State.READY)
        cancelled = SimpleNamespace(order_id=1, line_no=2, base_price_minor=999,
                                    quantity=1, state=OrderLine.State.CANCELLED)
        for rate, expected in ((0, 201), (1000, 181), (5000, 101), (10000, 0)):
            with self.subTest(rate=rate):
                self.assertEqual(totals([active, cancelled], defaultdict(list), rate), (201, expected))

    def test_safe_money_limits_apply_to_a_line_and_to_the_total(self):
        at_limit = SimpleNamespace(order_id=1, line_no=1, base_price_minor=MONEY_MAX, quantity=1, state="DRAFT")
        one_more = SimpleNamespace(order_id=1, line_no=2, base_price_minor=1, quantity=1, state="DRAFT")
        self.assertEqual(line_total(at_limit, []), MONEY_MAX)
        self.assertEqual(totals([at_limit], defaultdict(list), 5000), (MONEY_MAX, (MONEY_MAX + 1) // 2))
        with self.assertRaises(ValidationError):
            totals([at_limit, one_more], defaultdict(list), 0)
        at_limit.quantity = 2
        with self.assertRaises(ValidationError):
            line_total(at_limit, [])


class SelectionTests(SimpleTestCase):
    def setUp(self):
        self.option = SimpleNamespace(pk=11, archived_at=None, is_available=True, max_quantity=2)
        self.other_option = SimpleNamespace(pk=12, archived_at=None, is_available=True, max_quantity=1)
        self.group = SimpleNamespace(
            archived_at=None, min_choices=1, max_choices=1,
            options=SimpleNamespace(all=lambda: [self.option, self.other_option]),
        )
        self.variant = SimpleNamespace(
            archived_at=None, is_available=True, modifier_groups=SimpleNamespace(all=lambda: [self.group]),
            item=SimpleNamespace(archived_at=None, is_available=True, category=SimpleNamespace(archived_at=None)),
        )

    def test_group_counts_distinct_options_not_portions(self):
        self.assertEqual(validate_selection(self.variant, {11: 2}), [(self.group, self.option, 2)])
        for selection in ({}, {11: 1, 12: 1}, {11: 3}, {11: 1, 99: 1}):
            with self.subTest(selection=selection), self.assertRaises(ValidationError):
                validate_selection(self.variant, selection)

    def test_stop_list_rejects_submission_at_each_level(self):
        for target in (self.variant.item, self.variant, self.option):
            with self.subTest(target=target), self.assertRaises(Conflict):
                target.is_available = False
                try:
                    validate_selection(self.variant, {11: 1}, sending=True)
                finally:
                    target.is_available = True

    def test_modifier_signature_uses_historical_price_and_quantity_independent_of_order(self):
        a = SimpleNamespace(modifier_id=11, group_name="A", modifier_name="1", extra_minor=20, quantity=1)
        b = SimpleNamespace(modifier_id=12, group_name="B", modifier_name="2", extra_minor=40, quantity=2)
        signature = modifier_signature([a, b])
        self.assertEqual(modifier_signature([b, a]), signature)
        for field in ("extra_minor", "quantity"):
            altered = SimpleNamespace(**(vars(b) | {field: getattr(b, field) + 1}))
            self.assertNotEqual(modifier_signature([a, altered]), signature)
