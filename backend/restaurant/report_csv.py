import csv
from io import StringIO
from unicodedata import category


def safe_cell(value):
    for char in value:
        if char.isspace() or category(char) in {"Cc", "Cf"}:
            continue
        if char in "=+-@":
            return "'" + value
        break
    return value


def hundredths(value):
    return f"{value // 100},{value % 100:02d}"


def export(report):
    output = StringIO(newline="")
    writer = csv.writer(output, delimiter=";")
    writer.writerow(["Период", report["start"], report["end"]])
    for key, label in (
        ("revenue_minor", "Выручка, руб."), ("sales", "Продажи"), ("guests", "Гости"),
        ("average_minor", "Средний чек, руб."), ("cash_minor", "Наличные, руб."), ("card_minor", "Карта, руб."),
        ("cash_bp", "Наличные, %"), ("card_bp", "Карта, %"), ("discount_minor", "Скидки, руб."),
        ("cancelled_minor", "Отменённые отправленные позиции, руб."),
    ):
        value = report[key]
        writer.writerow([label, hundredths(value) if key.endswith(("_minor", "_bp")) else value])
    writer.writerow([])
    writer.writerow(["Время", "Выручка, руб."])
    for row in report["chart"]:
        writer.writerow([row["bucket"], hundredths(row["revenue_minor"])])
    writer.writerow([])
    writer.writerow(["ID сотрудника", "Сотрудник", "Продажи", "Выручка, руб."])
    for row in report["employees"]:
        writer.writerow([row["employee_id"], safe_cell(row["name"]), row["sales"], hundredths(row["revenue_minor"])])
    writer.writerow([])
    writer.writerow(["ID блюда", "Блюдо", "Количество"])
    for row in report["dishes"]:
        writer.writerow([row["item_id"], safe_cell(row["name"]), row["quantity"]])
    return output.getvalue().encode("utf-8-sig")
