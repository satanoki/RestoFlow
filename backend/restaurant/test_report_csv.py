import csv
from io import StringIO

from django.test import SimpleTestCase

from .models import OrderLine, SalesOrder
from .report_csv import safe_cell
from .test_reports import ReportFixture


class CsvCellTests(SimpleTestCase):
    def test_formula_prefixes_after_whitespace_and_controls(self):
        for prefix in ("", " ", "\t", "\r\n", "\x01", "\ufeff", "\u200b "):
            for char in "=+-@":
                value = prefix + char + "1"
                self.assertEqual(safe_cell(value), "'" + value)


class ExportTests(ReportFixture):
    def test_csv_matches_json_and_quotes_names(self):
        name = 'Чай; "чёрный"\nс лимоном'
        OrderLine.objects.update(item_name=name)
        SalesOrder.objects.filter(channel="DINE_IN").update(responsible_name="  =1")
        url = self.url + "csv/"
        denied = self.client_as(self.waiter).get(url, secure=True, HTTP_ACCEPT="text/csv")
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied["Content-Type"], "application/json")
        self.assertNotIn("revenue_minor", denied.json())
        response = self.office.get(url, self.filters, secure=True, HTTP_ACCEPT="text/csv")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, self.office.get(url, self.filters, secure=True).content)
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
        rows = list(csv.reader(StringIO(response.content.decode("utf-8-sig")), delimiter=";"))
        report = self.office.get(self.url, self.filters, secure=True).json()
        self.assertEqual([r[1] for r in rows[1:5]], ["1,39", str(report["sales"]), str(report["guests"]), "0,70"])
        self.assertIn(["00:00", "1,39"], rows)
        self.assertIn([str(self.waiter.pk), "'  =1", "1", "1,39"], rows)
        self.assertEqual(rows[-1], [str(self.variant.item_id), name, str(report["dishes"][0]["quantity"])])
