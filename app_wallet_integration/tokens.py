"""
Session token para el iframe (modo proveedor).

El backend del operador llama a /provider/launch/ con su API KEY (server-to-server) y
recibe un SESSION TOKEN corto, firmado y ligado a una GameSession concreta. El iframe
(navegador) usa ESE token para pedir estado y tirar — NUNCA la API key del operador,
que es un secreto que no debe salir del servidor del operador.

Es un JWT firmado con SECRET_KEY (stateless: cualquier instancia lo verifica sin BD).
La sesión sigue pudiendo invalidarse cerrando la GameSession (is_open=False).

Dos tipos (S9):
  - LANZAMIENTO ("launch"): el que va en la URL del iframe (?t=). Dura poco
    (EMBED_LAUNCH_TOKEN_TTL) y solo sirve para canjearlo UNA vez por el de juego. Si se
    filtra (historial, logs, src del iframe), ya está gastado o caducado.
  - JUEGO ("play"): lo devuelve el canje y el iframe lo guarda en memoria. Es el único que
    aceptan /embed/state y /embed/spin.
"""
import uuid
from datetime import timedelta

import jwt
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

_ALG = "HS256"
LAUNCH = "launch"
PLAY = "play"


def _lifetime() -> timedelta:
    return getattr(settings, "EMBED_SESSION_TOKEN_LIFETIME", timedelta(hours=8))


def launch_ttl() -> timedelta:
    return getattr(settings, "EMBED_LAUNCH_TOKEN_TTL", timedelta(minutes=10))


def _encode(game_session, typ, lifetime, now=None, **extra) -> str:
    now = now or timezone.now()
    op_id = game_session.player_session.operator_id if game_session.player_session else None
    payload = {
        "gs": str(game_session.id),
        "op": str(op_id) if op_id is not None else None,
        "typ": typ,
        "iat": int(now.timestamp()),
        "exp": int((now + lifetime).timestamp()),
        **extra,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=_ALG)


def make_session_token(game_session) -> str:
    """Token de JUEGO (8 h por defecto): el que usa el iframe tras el canje."""
    return _encode(game_session, PLAY, _lifetime())


def make_launch_token(game_session, *, now=None) -> str:
    """Token de LANZAMIENTO para la URL del iframe: corto y de un solo uso."""
    return _encode(game_session, LAUNCH, launch_ttl(), now=now, jti=uuid.uuid4().hex)


def _decode(raw: str):
    if not raw:
        return None
    try:
        return jwt.decode(raw, settings.SECRET_KEY, algorithms=[_ALG])
    except jwt.InvalidTokenError:
        return None


def read_session_token(raw: str):
    """Id de GameSession si `raw` es un token de JUEGO válido y vigente; si no, None.
    Los de lanzamiento y los antiguos sin tipo no sirven para jugar."""
    payload = _decode(raw)
    if not payload or payload.get("typ") != PLAY:
        return None
    return payload.get("gs")


def consume_launch_token(raw: str):
    """Canjea un token de LANZAMIENTO: devuelve su GameSession id la PRIMERA vez y None
    después (o si no es válido). El uso se marca en la caché compartida (Redis en
    producción) hasta que el token caduca; si la caché falla, se rechaza (falla cerrado)."""
    payload = _decode(raw)
    if not payload or payload.get("typ") != LAUNCH or not payload.get("jti"):
        return None
    remaining = int(payload["exp"] - timezone.now().timestamp())
    try:
        first_use = cache.add(f"embed-launch:{payload['jti']}", 1, timeout=max(remaining, 1) + 60)
    except Exception:  # noqa: BLE001 — sin caché no se puede garantizar el un solo uso
        return None
    return payload.get("gs") if first_use else None
