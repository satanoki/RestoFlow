from .settings_postgres import *  # noqa: F403
from .settings_postgres import DATABASES as POSTGRES_DATABASES


ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
DATABASES = {
    "default": {
        **POSTGRES_DATABASES["default"],
        "HOST": "db",
        "PORT": "5432",
        "NAME": "restoflow_compose",
        "TEST": {"NAME": "restoflow_compose_test"},
    },
}
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
ROOT_URLCONF = "restoflow.urls_compose"
