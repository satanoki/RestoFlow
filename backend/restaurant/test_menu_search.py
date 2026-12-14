from django.test import SimpleTestCase
from django.utils import timezone

from .menu_search import rank
from .models import MenuCategory, MenuItem, MenuVariant
from .test_api import APIBase


class TypoTests(SimpleTestCase):
    def test_edit_types_and_short_queries(self):
        for query in ("пиццаа", "пиццк", "пица", "пиццва", "пцица"):
            self.assertIsNotNone(rank("Пицца", query, query))
        self.assertIsNone(rank("Пицца", "пиа", "пиа"))
        self.assertIsNone(rank("Пицца", "бургер", "бургер"))


class SearchTests(APIBase):
    def test_global_results_include_stops_and_grouped_variants(self):
        self.item.name = "Пицца сырная"
        self.item.save()
        category = MenuCategory.objects.create(name="Другие", sort_order=2)
        pizza = MenuItem.objects.create(category=category, name="Пицца", is_available=False)
        for size in ("30", "40"):
            MenuVariant.objects.create(item=pizza, name=size, is_available=True, price_minor=99)
        MenuItem.objects.create(category=category, name="Пицца старая", is_available=True, archived_at=timezone.now())
        client = self.login("WAITER")
        for q in ("ПИццА", "gbwwf", "пиццк", "пцица", "ицц"):
            result = client.get("/api/menu/", {"q": q, "category_id": self.category.pk}, secure=True).json()
            dishes = [dish for cat in result for dish in cat["items"]]
            self.assertEqual(len(dishes), 2)
            if q in ("ПИццА", "gbwwf"):
                self.assertEqual(dishes[0]["id"], pizza.pk)
                self.assertFalse(dishes[0]["is_orderable"])
                self.assertEqual(len(dishes[0]["variants"]), 2)
        self.assertEqual(self.get(client, "/api/menu/?q=zzzzzz").json(), [])
        self.assertEqual(self.get(client, "/api/menu/?q=" + "a" * 161).status_code, 400)
        self.assertEqual(self.get(client, "/api/menu/?q=").json(), self.get(client, "/api/menu/").json())

    def test_russian_keyboard_for_english_and_no_kitchen_prices(self):
        self.item.name = "Coffee"
        self.item.save()
        result = self.get(self.login("COOK"), "/api/menu/?q=сщаауу").json()
        self.assertEqual(result[0]["items"][0]["id"], self.item.pk)
        self.assertNotIn("minor", str(result))
