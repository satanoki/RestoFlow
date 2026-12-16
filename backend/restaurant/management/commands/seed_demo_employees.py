import os
import sys
from getpass import getpass

from django.conf import settings

from django.contrib.auth.hashers import check_password, make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, connection, transaction
from django.views.decorators.debug import sensitive_variables

from ...access import pin_hashes, pin_keys, valid_pin
from ...api_errors import LoginUnavailable
from ...models import Employee


DEMO_EMPLOYEES = (
    ("demo_admin", "Демо-администратор", Employee.Role.ADMIN),
    ("demo_waiter", "Демо-официант", Employee.Role.WAITER),
    ("demo_cook", "Демо-повар", Employee.Role.COOK),
)


class Command(BaseCommand):
    help = "Create fictitious PIN employees in the isolated local demo database."

    @sensitive_variables()
    def handle(self, *args, **options):
        database = connection.settings_dict["NAME"]
        isolated_profiles = {
            "restoflow.settings_swagger_local": "restoflow_swagger",
            "restoflow.settings_compose": "restoflow_compose",
        }
        allowed = database in {"restoflow", "restoflow_test"} or (
            database == isolated_profiles.get(settings.SETTINGS_MODULE)
        )
        if connection.vendor != "postgresql" or not allowed:
            raise CommandError("Use the isolated RestoFlow PostgreSQL profile.")
        try:
            keys = pin_keys()
        except LoginUnavailable:
            raise CommandError("Configure two distinct environment PIN keys of at least 32 bytes.") from None
        prepared = []
        for username, name, role in DEMO_EMPLOYEES:
            pin = os.environ.get(f"RESTOFLOW_DEMO_{role}_PIN")
            if pin is None:
                # getpass can fall back to echoing input when there is no terminal.
                if not sys.stdin.isatty():
                    raise CommandError("Use an interactive terminal or provide PINs through the environment.")
                pin = getpass(f"PIN ({role}): ")
            if not valid_pin(pin):
                raise CommandError(f"PIN must be four ASCII digits ({role}).")
            lookup, value = pin_hashes(pin, keys)
            prepared.append((username, name, role, lookup, value))
        if len({lookup for _, _, _, lookup, _ in prepared}) != len(prepared):
            raise CommandError("Demo PINs must be distinct.")
        created = 0
        try:
            with transaction.atomic():
                for username, name, role, lookup, value in prepared:
                    employee, added = Employee.objects.get_or_create(
                        username=username, defaults={"display_name": name, "role": role, "pin_lookup": lookup,
                                                     "password": make_password(value)},
                    )
                    if not added and (not employee.is_active or employee.role != role or employee.pin_lookup != lookup
                                      or not check_password(value, employee.password)):
                        raise CommandError(f"Existing demo account conflicts ({role}).")
                    created += added
        except IntegrityError:
            raise CommandError("A demo employee or PIN conflicts with an existing account.") from None
        self.stdout.write(f"Demo employees: created={created} matched={len(prepared) - created}")
