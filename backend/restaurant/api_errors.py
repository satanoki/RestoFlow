from django.http import JsonResponse
from django.views.debug import SafeExceptionReporterFilter
from rest_framework.exceptions import APIException


class Conflict(APIException):
    status_code = 409
    default_code = "conflict"


class LoginFailed(APIException):
    status_code = 401
    default_code = "invalid_credentials"
    default_detail = "Не удалось войти с указанными данными."


class LoginUnavailable(APIException):
    status_code = 503
    default_code = "login_unavailable"
    default_detail = "Вход временно недоступен."


class PinLoginReporterFilter(SafeExceptionReporterFilter):
    def get_traceback_frame_variables(self, request, tb_frame):
        # Parsed JSON can appear in DRF and decoder frames under arbitrary names.
        return [(name, self.cleansed_substitute) for name in tb_frame.f_locals]


def exception_handler(exc, context):
    from rest_framework.views import exception_handler as default_exception_handler

    response = default_exception_handler(exc, context)
    if response is not None:
        if isinstance(response.data, dict) and "detail" in response.data:
            detail = response.data["detail"]
            response.data = {"code": getattr(detail, "code", "error"), "detail": detail}
        else:
            response.data = {"code": "invalid_request", "detail": "Проверьте поля запроса.", "fields": response.data}
    return response


def csrf_failure(request, reason=""):
    return JsonResponse({"code": "csrf_failed", "detail": "Не удалось проверить CSRF-токен."}, status=403)
