import os

from .settings import (
    ALLOWED_HOSTS,
    DEFAULT_AUTO_FIELD,
    LANGUAGE_CODE,
    MIDDLEWARE,
    REST_FRAMEWORK,
    TIME_ZONE,
    USE_TZ,
)

DEBUG = False
SECRET_KEY = os.environ["RESTOFLOW_DJANGO_SECRET_KEY"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
ROOT_URLCONF = "restoflow.urls_postgres"
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "rest_framework",
    "restaurant",
]
AUTH_USER_MODEL = "restaurant.Employee"
AUTHENTICATION_BACKENDS = []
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
