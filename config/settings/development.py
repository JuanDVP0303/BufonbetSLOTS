"""Configuración de desarrollo."""
from .base import *  # noqa: F401,F403
import os

DEBUG = True
ALLOWED_HOSTS = ["*"]

# Solo desarrollo: clave local si no hay DJANGO_SECRET_KEY. Producción nunca la usa.
if not SECRET_KEY:
    SECRET_KEY = "insecure-development-only-key-never-use-in-production"

# En local, tu Gangabet puede correr en cualquier puerto: se permite todo origen.
# La auth va por cabecera (no cookies), así que esto es seguro para pruebas locales.
# En producción NO se usa: allí manda CORS_ALLOWED_ORIGINS (dominios reales).
CORS_ALLOW_ALL_ORIGINS = True

# Necesario para que Django reconozca el protocolo correcto detrás de Nginx

# La cookie de sesión de las cuentas viaja por http en local.
AUTH_COOKIE_SECURE = False
