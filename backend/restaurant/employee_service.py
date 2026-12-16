from uuid import uuid4

from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.views.decorators.debug import sensitive_variables
from rest_framework.exceptions import NotFound

from . import dal
from .access import pin_hashes, pin_keys, require_current_access
from .api_errors import Conflict
from .models import Employee, SalesOrder
from .order_service import begin_command, record_command, require_expected_fields


def employee_data(employee):
    return {"id": employee.pk, "display_name": employee.display_name,
            "role": employee.role, "is_active": employee.is_active}


def get_employee(pk, *, lock=False):
    employee = dal.lock_employee(pk) if lock else Employee.objects.filter(pk=pk).first()
    if employee is None:
        raise NotFound("Сотрудник не найден.")
    return employee


def check_transition(employee, before):
    if before["is_active"] and (not employee.is_active or employee.role != before["role"]):
        if before["role"] == Employee.Role.ADMIN:
            others = Employee.objects.filter(is_active=True, role=Employee.Role.ADMIN).exclude(pk=employee.pk)
            if not others.exists():
                raise Conflict("Необходим хотя бы один активный администратор.")
        if (
            before["role"] == Employee.Role.WAITER
            and SalesOrder.objects.filter(responsible=employee, state=SalesOrder.State.OPEN).exists()
        ):
            raise Conflict("Сначала передайте открытые заказы другому официанту.")


@transaction.atomic
@sensitive_variables()
def execute(actor, operation, key, pk, data):
    fields = data.copy()
    pin = fields.pop("pin", None)
    # Only public fields enter the request fingerprint. A retry must still match the active credential.
    command, digest = begin_command(actor, operation, key, {"id": pk}, fields)
    dal.lock_employee_changes()
    require_current_access(actor)
    if command:
        if command.request_hash != digest:
            raise Conflict("Этот UUID уже использован для другого запроса.")
        if pin is not None:
            current = get_employee(command.receipt["id"])
            if not check_password(pin_hashes(pin, pin_keys())[1], current.password):
                raise Conflict("Повтор команды не соответствует текущим данным.")
        return command.status_code, command.receipt

    expected = fields.pop("expected", None)
    if pk is None:
        employee = Employee(username=uuid4().hex)
        before = None
    else:
        employee = get_employee(pk, lock=True)
        before = employee_data(employee)
        require_expected_fields(before, expected)
    for field, value in fields.items():
        setattr(employee, field, value)
    if before:
        check_transition(employee, before)
        if pin is not None or before["role"] != employee.role or before["is_active"] != employee.is_active:
            employee.auth_version += 1
    if pin is not None:
        lookup, transformed = pin_hashes(pin, pin_keys())
        if Employee.objects.filter(pin_lookup=lookup).exclude(pk=pk).exists():
            raise Conflict("Указанный PIN недоступен.")
        employee.pin_lookup = lookup
        employee.password = make_password(transformed)
    if before is None:
        employee.save()
    else:
        updates = set(fields) | {"auth_version"}
        if pin is not None:
            updates.update({"password", "pin_lookup"})
        employee.save(update_fields=updates)
    return record_command(actor, operation, key, digest, 201 if pk is None else 200, {"id": employee.pk},
                          action_name=operation.upper(), subject_type="employee", subject=employee.pk,
                          before=before, after=employee_data(employee))
