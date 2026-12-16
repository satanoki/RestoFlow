import os
import sys
from datetime import datetime, time, timedelta
from getpass import getpass
from random import Random

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from pos.models import Category, Dish, Employee, Order, OrderEvent, OrderItem, Table

STAFF = [
    ("demo_admin", "Анна", "Администратор", "admin"),
    ("demo_waiter", "Максим", "Официант", "waiter"),
    ("demo_cook", "Ирина", "Повар", "cook"),
]
MENU = {
    "Завтраки": [("Сырники со сметаной", 420), ("Омлет с зеленью", 360),
                 ("Каша овсяная", 280), ("Тост с авокадо", 520), ("Яйца бенедикт", 540)],
    "Салаты": [("Цезарь с курицей", 560), ("Греческий салат", 470),
               ("Салат с ростбифом", 650), ("Овощной салат", 390), ("Салат с тунцом", 590)],
    "Супы": [("Борщ со сметаной", 430), ("Куриная лапша", 380), ("Тыквенный крем-суп", 450),
             ("Уха", 520), ("Томатный суп", 410)],
    "Горячее": [("Паста с курицей", 590), ("Ризотто с грибами", 620), ("Курица гриль", 680),
                ("Стейк из лосося", 890), ("Бургер с говядиной", 640), ("Пельмени домашние", 510)],
    "Десерты": [("Медовик", 350), ("Чизкейк", 390), ("Шоколадный брауни", 330),
                ("Яблочный штрудель", 360), ("Мороженое", 260)],
    "Напитки": [("Капучино", 240), ("Американо", 180), ("Чай с облепихой", 320),
                ("Домашний лимонад", 290), ("Ягодный морс", 210)],
}


class Command(BaseCommand):
    help = "Добавить вымышленные данные для локальной демонстрации."

    @transaction.atomic
    @sensitive_variables("password")
    def handle(self, *args, **options):
        existing = set(Employee.objects.filter(username__in=[entry[0] for entry in STAFF])
                       .values_list("username", flat=True))
        missing = [entry for entry in STAFF if entry[0] not in existing]
        if missing:
            password = os.environ.get("RESTOFLOW_LEGACY_DEMO_PASSWORD")
            if password is None:
                if not sys.stdin.isatty():
                    raise CommandError("Введите пароль в терминале или задайте RESTOFLOW_LEGACY_DEMO_PASSWORD.")
                password = getpass("Пароль для новых демонстрационных сотрудников: ")
            if not password.strip():
                raise CommandError("Пароль для демонстрационных сотрудников не может быть пустым.")
            try:
                validate_password(password)
            except ValidationError as error:
                raise CommandError(" ".join(error.messages)) from None
            for username, name, surname, role in missing:
                Employee.objects.create_user(username=username, password=password,
                                             first_name=name, last_name=surname, role=role)
        dishes = []
        for category_name, entries in MENU.items():
            category, _ = Category.objects.get_or_create(name=category_name)
            for name, price in entries:
                dish, _ = Dish.objects.get_or_create(name=name, defaults={
                    "category": category, "price": price * 100,
                })
                dishes.append(dish)
        tables = [
            Table.objects.get_or_create(number=number, defaults={"seats": 2 if number < 5
                                                                  else 4 if number < 11 else 6})[0]
            for number in range(1, 13)
        ]
        if Order.objects.exists():
            self.stdout.write("Демо-справочники готовы. Существующие заказы сохранены.")
            return

        rng = Random(31)
        now = timezone.now()
        employee = Employee.objects.get(username="demo_waiter")

        def make_order(status, moment, table=None, comment=""):
            completed = status == Order.Status.COMPLETED
            order = Order.objects.create(
                employee=employee, table=table, status=status, comment=comment,
                completed_at=moment if completed else None, paid_at=moment if completed else None,
                payment=rng.choice(Order.Payment.values) if completed else "",
            )
            entries = [
                OrderItem(order=order, dish=dish, name=dish.name, price=dish.price,
                          quantity=rng.randint(1, 3))
                for dish in rng.sample(dishes, rng.randint(2, 4))
            ]
            OrderItem.objects.bulk_create(entries)
            Order.objects.filter(pk=order.pk).update(
                created_at=moment - timedelta(minutes=12) if completed else moment,
                total=sum(item.price * item.quantity for item in entries),
            )
            event = OrderEvent.objects.create(order=order, employee=employee, action=status)
            OrderEvent.objects.filter(pk=event.pk).update(created_at=moment)

        for days in range(1, 29):
            date = timezone.localdate(now) - timedelta(days=days)
            for index in range(rng.randint(2, 8)):
                moment = timezone.make_aware(datetime.combine(date, time(11 + index, 25)))
                make_order(Order.Status.COMPLETED, moment, rng.choice(tables + [None]))
        for minutes in (15, 32, 50):
            make_order(Order.Status.COMPLETED, now - timedelta(minutes=minutes), rng.choice(tables))
        make_order(Order.Status.CANCELLED, now - timedelta(minutes=55), comment="Гость отменил заказ")
        for index, (status, table) in enumerate(zip(
            [Order.Status.NEW, Order.Status.ACCEPTED, Order.Status.COOKING, Order.Status.READY, Order.Status.SERVED],
            [tables[0], None, tables[4], tables[7], tables[10]],
        )):
            make_order(status, now - timedelta(minutes=4 + index * 6), table,
                       "Подать напитки сразу" if index == 0 else "")
        self.stdout.write(self.style.SUCCESS("Демонстрационные данные готовы."))
