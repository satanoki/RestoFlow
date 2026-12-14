import hmac
import os
import re
from ipaddress import ip_address

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.backends import BaseBackend
from django.contrib.auth.hashers import check_password, make_password
from django.views.decorators.debug import sensitive_variables
from drf_spectacular.authentication import SessionScheme
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import NotAuthenticated, PermissionDenied, Throttled

from .api_errors import LoginUnavailable
from .dal import consume_pin_attempt
from .models import Employee


MODULES = {
    Employee.Role.WAITER: ("POS", "Waiter"),
    Employee.Role.COOK: ("Kitchen",),
    Employee.Role.ADMIN: ("POS", "Kitchen", "Office"),
}
ORDER_WORK = {(Employee.Role.WAITER, "POS"), (Employee.Role.WAITER, "Waiter"), (Employee.Role.ADMIN, "POS")}
KITCHEN_WORK = {(Employee.Role.COOK, "Kitchen"), (Employee.Role.ADMIN, "Kitchen")}
OFFICE = {(Employee.Role.ADMIN, "Office")}
HISTORY = OFFICE | {(Employee.Role.WAITER, "POS"), (Employee.Role.WAITER, "Waiter")}


def require_current_access(actor):
    if not Employee.objects.filter(pk=actor.pk, is_active=True, role=actor.role,
                                   auth_version=actor.auth_version).exists():
        raise PermissionDenied("Права изменились. Войдите заново.")


def require_context(request, allowed):
    if (request.user.role, request.session.get("work_module")) not in allowed:
        raise PermissionDenied("Операция недоступна в этой роли и рабочем модуле.")


@sensitive_variables()
def pin_keys():
    lookup = os.environ.get("RESTOFLOW_PIN_LOOKUP_KEY", "").encode()
    verify = os.environ.get("RESTOFLOW_PIN_VERIFY_KEY", "").encode()
    if min(len(lookup), len(verify)) < 32 or hmac.compare_digest(lookup, verify):
        raise LoginUnavailable()
    return lookup, verify


@sensitive_variables()
def digest(key, domain, value):
    return hmac.digest(key, domain + value.encode(), "sha256").hex()


@sensitive_variables()
def pin_hashes(pin, keys):
    lookup, verify = keys
    return digest(lookup, b"pin-lookup:", pin), digest(verify, b"pin-verify:", pin)


@sensitive_variables()
def valid_pin(pin):
    return isinstance(pin, str) and re.fullmatch(r"[0-9]{4}", pin) is not None


def login_source(request):
    peer = request.META.get("REMOTE_ADDR", "")
    trusted = getattr(settings, "RESTOFLOW_TRUSTED_PIN_PROXIES", ())
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    # Only the address appended by the trusted immediate peer is used.
    address = forwarded.rsplit(",", 1)[-1].strip() if peer in trusted and forwarded else peer
    try:
        return ip_address(address).compressed
    except ValueError:
        return "unknown"


@sensitive_variables()
def check_login_limit(request, key):
    source = digest(key, b"pin-source:", login_source(request))
    for bucket, limit in ((source, 20), ("global", 60)):
        wait = consume_pin_attempt(bucket, limit)
        if wait:
            raise Throttled(wait=wait, detail="Слишком много попыток входа. Повторите позже.")


class PinBackend(BaseBackend):
    @sensitive_variables()
    def authenticate(self, request, password=None, module=None, **credentials):
        if request is None or not valid_pin(password):
            return None
        keys = pin_keys()
        check_login_limit(request, keys[0])
        lookup, transformed = pin_hashes(password, keys)
        employee = Employee.objects.filter(pin_lookup=lookup).first()
        if employee is None:
            make_password(transformed)
            return None
        # A concurrent authentication must not overwrite a changed password hash.
        if not check_password(transformed, employee.password):
            return None
        if employee.is_active and module in MODULES.get(employee.role, ()):
            return employee
        return None

    def get_user(self, user_id):
        return Employee.objects.filter(pk=user_id).first()


class VersionedSessionAuthentication(SessionAuthentication):
    def authenticate(self, request):
        employee = request._request.user
        if not employee.is_authenticated:
            return None
        session = request.session
        if (
            not employee.is_active
            or session.get("auth_version") != employee.auth_version
            or session.get("work_module") not in MODULES.get(employee.role, ())
        ):
            logout(request._request)
            raise NotAuthenticated("Сессия недействительна. Войдите заново.")
        return super().authenticate(request)

    def authenticate_header(self, request):
        return "Session"


class VersionedSessionScheme(SessionScheme):
    target_class = "restaurant.access.VersionedSessionAuthentication"

    def get_security_definition(self, auto_schema):
        return {
            **super().get_security_definition(auto_schema),
            "description": "Сессионная cookie после PIN-входа. Изменяющие запросы требуют X-CSRFToken.",
        }
