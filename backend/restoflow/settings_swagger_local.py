from .settings_postgres import *
from .settings_postgres import DATABASES as POSTGRES_DATABASES

# The Swagger scenario writes to a separate database on the existing local server.
DATABASES = {
    "default": {
        **POSTGRES_DATABASES["default"],
        "NAME": "restoflow_swagger",
        "TEST": {"NAME": "restoflow_swagger_test"},
    },
}
ALLOWED_HOSTS = ["localhost"]
SECURE_PROXY_SSL_HEADER = None
RESTOFLOW_TRUSTED_PIN_PROXIES = ()
