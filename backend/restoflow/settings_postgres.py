import os

from . import settings as base_settings

ALLOWED_HOSTS = base_settings.ALLOWED_HOSTS
DEFAULT_AUTO_FIELD = base_settings.DEFAULT_AUTO_FIELD
LANGUAGE_CODE = base_settings.LANGUAGE_CODE
MIDDLEWARE = base_settings.MIDDLEWARE
TIME_ZONE = base_settings.TIME_ZONE
USE_TZ = base_settings.USE_TZ

DEBUG = False
SECRET_KEY = os.environ["RESTOFLOW_DJANGO_SECRET_KEY"]
SECURE_SSL_REDIRECT = True
if os.environ.get("RESTOFLOW_TLS_PROXY") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
ROOT_URLCONF = "restoflow.urls_postgres"
CSRF_FAILURE_VIEW = "restaurant.api_errors.csrf_failure"
RESTOFLOW_TRUSTED_PIN_PROXIES = tuple(
    peer.strip() for peer in os.environ.get("RESTOFLOW_TRUSTED_PIN_PROXIES", "").split(",") if peer.strip()
)
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "drf_spectacular_sidecar",
    "restaurant",
]
AUTH_USER_MODEL = "restaurant.Employee"
AUTHENTICATION_BACKENDS = ["restaurant.access.PinBackend"]
SESSION_COOKIE_HTTPONLY = True
STATIC_URL = "/static/"
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}]
REST_FRAMEWORK = {
    **base_settings.REST_FRAMEWORK,
    "DEFAULT_AUTHENTICATION_CLASSES": ["restaurant.access.VersionedSessionAuthentication"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "restaurant.api_errors.exception_handler",
}
SPECTACULAR_SETTINGS = {
    "TITLE": "RestoFlow API",
    "VERSION": "1.0",
    "OAS_VERSION": "3.0.3",
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.hooks.postprocess_schema_enums",
        "restaurant.api_schema.response_projections",
    ],
    "SERVE_AUTHENTICATION": [],
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "ENUM_NAME_OVERRIDES": {
        "SalesOrderState": "restaurant.models.SalesOrder.State",
        "OrderLineState": "restaurant.models.OrderLine.State",
        "ClosedOrderState": ["CLOSED"],
    },
    "SWAGGER_UI_SETTINGS": """{
      deepLinking: true,
      persistAuthorization: false,
      requestInterceptor: async function(request) {
        const url = new URL(request.url, window.location.origin);
        if (url.origin === window.location.origin && !['GET', 'HEAD', 'OPTIONS'].includes(request.method)) {
          const response = await fetch('/api/auth/csrf/', {cache: 'no-store', credentials: 'same-origin'});
          if (!response.ok) throw new Error('Unable to obtain a CSRF token');
          request.headers['X-CSRFToken'] = (await response.json()).csrf_token;
        }
        return request;
      }
    }""",
}
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": "127.0.0.1",
        "PORT": os.environ.get("RESTOFLOW_PG_PORT", "55432"),
        "NAME": "restoflow",
        "USER": "restoflow",
        "PASSWORD": os.environ["RESTOFLOW_PG_PASSWORD"],
        "TEST": {"NAME": "restoflow_test"},
    },
}
