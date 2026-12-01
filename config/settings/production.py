"""Configuración de producción. Endurecer antes de exponer con dinero real."""
from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403

DEBUG = False

# La SECRET_KEY firma los tokens del iframe y los JWT: sin una propia, cualquiera podría
# falsificarlos. Se rechaza vacía o con el antiguo valor de ejemplo del repositorio.
if SECRET_KEY in ("", "unsafe-dev-key-CHANGE-ME"):  # noqa: F405
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY es obligatoria en producción: define una clave larga y aleatoria "
        "propia de este entorno (p. ej. python -c 'import secrets; print(secrets.token_urlsafe(64))')."
    )

# Hosts explícitos: con "*" Django acepta cualquier cabecera Host, y la embed_url se
# construye con el host de la petición (app_game/api.py, _public_origin).
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:  # noqa: F405
    raise ImproperlyConfigured(
        "DJANGO_ALLOWED_HOSTS es obligatoria en producción y no puede contener '*': "
        "lista los dominios reales (p. ej. motorprueba.gangabet.mx)."
    )

# El admin de Django no tiene límite de intentos en su login: apagado salvo que se pida.
ADMIN_ENABLED = env.bool("DJANGO_ADMIN_ENABLED", default=False)  # noqa: F405

# Seguridad de transporte
AUTH_COOKIE_SECURE = True
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# El embebido en iframe se autoriza por operador mediante CSP frame-ancestors,
# usando Operator.allowed_iframe_origins. No usar X-Frame-Options global.

# Logs a stderr (supervisor los guarda). El LOGGING por defecto de Django solo escribe en
# consola con DEBUG=True y manda los 500 por correo (sin configurar): sin esto, en
# producción los errores y los avisos de seguridad no quedaban en ningún sitio.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"stderr": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["stderr"], "level": "WARNING"},
    "loggers": {
        # Errores de petición (500) y avisos de seguridad (DisallowedHost, etc.).
        "django": {"handlers": ["stderr"], "level": "WARNING", "propagate": False},
    },
}
