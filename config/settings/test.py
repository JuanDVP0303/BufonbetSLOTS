"""
Configuración de TEST, aislada del entorno local.

- NO lee .env (DJANGO_SKIP_DOTENV): nunca hereda la base de datos ni los secretos
  locales, aunque existan.
- Base de datos: PostgreSQL desechable si se define SLOT_TEST_PG_HOST (necesario para
  probar los bloqueos SELECT ... FOR UPDATE); si no, SQLite en memoria (los tests de
  concurrencia se saltan).

Ejemplo con un PostgreSQL local de usar y tirar:
    SLOT_TEST_PG_HOST=127.0.0.1 SLOT_TEST_PG_PORT=55432 SLOT_TEST_PG_USER=slot_test pytest
"""
import os

os.environ["DJANGO_SKIP_DOTENV"] = "1"

from .base import *  # noqa: E402,F401,F403

SECRET_KEY = "test-only-signing-key-not-a-secret-0123456789abcdef"
DEBUG = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
# Sin límites por defecto: los tests que los prueban los activan con override_settings.
SLOT_THROTTLE_RATES = {"spin": None, "login_ip": None, "login_account": None, "register_ip": None}

_PG_HOST = os.environ.get("SLOT_TEST_PG_HOST")
if _PG_HOST:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": _PG_HOST,
            "PORT": os.environ.get("SLOT_TEST_PG_PORT", "5432"),
            "USER": os.environ.get("SLOT_TEST_PG_USER", "postgres"),
            "PASSWORD": os.environ.get("SLOT_TEST_PG_PASSWORD", ""),
            "NAME": os.environ.get("SLOT_TEST_PG_NAME", "slot_test"),
        }
    }
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
