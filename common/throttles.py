"""
Límites de frecuencia (S4).

Las tasas se leen de settings.SLOT_THROTTLE_RATES EN CADA PETICIÓN (no al importar DRF,
que las congela en la clase), así se pueden ajustar por entorno y en los tests. Una tasa
None desactiva ese límite.

El contador vive en la caché por defecto: con varios workers de Gunicorn hay que usar
una caché compartida (CACHE_URL=redis://...), o cada proceso cuenta por separado.
"""
import hashlib
import logging
import uuid

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from rest_framework.throttling import SimpleRateThrottle

logger = logging.getLogger(__name__)


class SettingsRateThrottle(SimpleRateThrottle):
    def get_rate(self):
        rates = getattr(settings, "SLOT_THROTTLE_RATES", {})
        if self.scope not in rates:
            raise ImproperlyConfigured(f"Falta SLOT_THROTTLE_RATES['{self.scope}'].")
        return rates[self.scope]

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except Exception:  # noqa: BLE001
            # Si la caché (Redis) cae, se deja pasar y se registra: el límite protege la
            # disponibilidad, no debe tumbar el juego. El dinero lo protegen los locks.
            logger.exception("Throttle %s sin caché disponible; se permite la petición.", self.scope)
            return True

    def key_for(self, ident):
        return self.cache_format % {"scope": self.scope, "ident": ident}


class SpinSessionThrottle(SettingsRateThrottle):
    """Giros por GameSession: del token del iframe, o del campo game_session del body."""

    scope = "spin"

    def get_cache_key(self, request, view):
        gs = getattr(request, "game_session", None)  # lo adjunta HasSessionToken (iframe)
        if gs is not None:
            return self.key_for(f"gs-{gs.pk}")
        raw = request.data.get("game_session") if hasattr(request.data, "get") else None
        try:
            return self.key_for(f"gs-{uuid.UUID(str(raw))}")
        except (TypeError, ValueError):
            pass
        if request.user and request.user.is_authenticated:
            return self.key_for(f"user-{request.user.pk}")
        return self.key_for(f"ip-{self.get_ident(request)}")


class LoginIpThrottle(SettingsRateThrottle):
    """Intentos de login por IP de origen."""

    scope = "login_ip"

    def get_cache_key(self, request, view):
        return self.key_for(self.get_ident(request))


class LoginAccountThrottle(SettingsRateThrottle):
    """Intentos de login por cuenta, venga de la IP que venga (fuerza bruta distribuida)."""

    scope = "login_account"

    def get_cache_key(self, request, view):
        email = (request.data.get("email") or "") if hasattr(request.data, "get") else ""
        email = str(email).strip().lower()
        if not email:
            return None
        return self.key_for(hashlib.sha256(email.encode()).hexdigest())


class RegisterIpThrottle(SettingsRateThrottle):
    """Altas de cuenta por IP de origen."""

    scope = "register_ip"

    def get_cache_key(self, request, view):
        return self.key_for(self.get_ident(request))
