"""
Clientes de billetera.

DEMO (fun-money): billetera INTERNA sin I/O externo. El saldo lo lleva SlotForge.

SEAMLESS (dinero real): en cada tiro SlotForge llama por HTTP a la billetera del
operador para DEBITAR la apuesta y ACREDITAR el premio. El saldo real vive en el
operador; SlotForge solo lo mueve. Las llamadas van FIRMADAS con HMAC-SHA256 para que
el operador verifique que vienen de nosotros. La idempotencia (idempotency_key única
por tiro) evita duplicar débitos/créditos en reintentos.

Contrato del operador (3 endpoints que EXPONE el operador y que NOSOTROS llamamos):
    POST {wallet_base_url}/slotforge/wallet/debit/
    POST {wallet_base_url}/slotforge/wallet/credit/
    POST {wallet_base_url}/slotforge/wallet/rollback/
    Header:  X-SlotForge-Signature: t=<unix>,v1=<hmac_sha256_hex(secret, "<t>.<body>")>
             (el operador rechaza firmas de más de SIGNATURE_TOLERANCE_SECONDS: anti-replay;
             verify_signature es la verificación de referencia)
    Body:    {"player_id","amount","currency","idempotency_key","round_id"}
    Respuesta OK (200): {"balance": <int menor>, "external_reference": "<str>"}
    Saldo insuficiente: 402 (o {"error":"insufficient_funds"}) => se rechaza el tiro.
"""
import hashlib
import hmac
import json
import os
import re
import time
import urllib.error
import urllib.request

from django.conf import settings

from .models import WalletMode
from .urlsafety import UnsafeWalletUrl, check_wallet_url


class WalletError(Exception):
    """Fallo genérico de billetera (red, 5xx, respuesta inválida)."""


class InsufficientWalletFunds(WalletError):
    """El operador rechazó el débito por saldo insuficiente."""


class BaseWalletClient:
    def debit(self, *, external_player_id, amount, currency, idempotency_key, reference):
        raise NotImplementedError

    def credit(self, *, external_player_id, amount, currency, idempotency_key, reference):
        raise NotImplementedError

    def rollback(self, *, external_player_id, amount, currency, idempotency_key, reference):
        raise NotImplementedError


class DemoWalletClient(BaseWalletClient):
    """Billetera interna para demo. Siempre confirma; no valida saldo real."""

    def debit(self, *, external_player_id, amount, currency, idempotency_key, reference):
        return {"status": "CONFIRMED", "external_reference": f"demo-debit-{idempotency_key}"}

    def credit(self, *, external_player_id, amount, currency, idempotency_key, reference):
        return {"status": "CONFIRMED", "external_reference": f"demo-credit-{idempotency_key}"}

    def rollback(self, *, external_player_id, amount, currency, idempotency_key, reference):
        return {"status": "CONFIRMED", "external_reference": f"demo-rollback-{idempotency_key}"}


SIGNATURE_TOLERANCE_SECONDS = 300


def _digest(secret: bytes, ts: int, body: bytes) -> str:
    return hmac.new(secret, f"{ts}.".encode() + body, hashlib.sha256).hexdigest()


def sign_body(secret: bytes, body: bytes, *, now=None) -> str:
    """Valor de X-SlotForge-Signature: `t=<unix>,v1=<hmac hex de "<t>.<body>">`."""
    ts = int(time.time() if now is None else now)
    return f"t={ts},v1={_digest(secret, ts, body)}"


def signature_header(secret: bytes, body: bytes) -> str:
    """Firma que se envía. WALLET_LEGACY_SIGNATURE=1 vuelve al formato antiguo (HMAC del body,
    sin marca de tiempo) SOLO mientras un operador migra su verificación: permite reenvíos."""
    if getattr(settings, "WALLET_LEGACY_SIGNATURE", False):
        return hmac.new(secret, body, hashlib.sha256).hexdigest()
    return sign_body(secret, body)


def verify_signature(secret, header: str, body: bytes, *, now=None,
                     tolerance=SIGNATURE_TOLERANCE_SECONDS) -> bool:
    """Verificación de referencia para el operador (la misma lógica que deben implementar):
    firma correcta en tiempo constante y marca de tiempo a menos de `tolerance` segundos."""
    if isinstance(secret, str):
        secret = secret.encode()
    try:
        parts = dict(item.split("=", 1) for item in (header or "").split(","))
        ts = int(parts["t"])
        given = parts["v1"]
    except (KeyError, ValueError):
        return False
    current = time.time() if now is None else now
    if abs(current - ts) > tolerance:
        return False
    return hmac.compare_digest(given, _digest(secret, ts, body))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Una redirección de la billetera es un error, no se sigue: podría llevar a un host
    interno que la comprobación de la URL no vio."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class HttpWalletClient(BaseWalletClient):
    """
    Billetera REAL del operador (seamless). Llama a los endpoints del operador con
    firma HMAC. Devuelve el payload del operador (incluye `balance` real).
    """

    def __init__(self, operator, secret: str, timeout: int = 10):
        self.base = operator.wallet_base_url.rstrip("/")
        self.secret = secret.encode()
        self.timeout = timeout

    def _post(self, action, *, external_player_id, amount, currency, idempotency_key, reference):
        payload = {
            "player_id": external_player_id,
            "amount": int(amount),
            "currency": currency,
            "idempotency_key": idempotency_key,
            "round_id": reference,
        }
        # Firma sobre "<marca de tiempo>.<body EXACTO>" (bytes, sin espacios): con la marca
        # de tiempo dentro, una petición capturada no se puede reenviar más tarde.
        body = json.dumps(payload, separators=(",", ":")).encode()
        signature = signature_header(self.secret, body)
        url = f"{self.base}/slotforge/wallet/{action}/"
        try:
            check_wallet_url(url)  # otra vez aquí: la URL pudo guardarse antes o el DNS cambiar
        except UnsafeWalletUrl as exc:
            raise WalletError(str(exc)) from None
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Content-Type": "application/json", "X-SlotForge-Signature": signature},
        )
        try:
            with _OPENER.open(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode()
            except Exception:
                pass
            if exc.code == 402 or "insufficient" in detail.lower():
                raise InsufficientWalletFunds(detail or "Saldo insuficiente en el operador.")
            raise WalletError(f"Billetera del operador respondió {exc.code}: {detail}")
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise WalletError(f"No se pudo contactar la billetera del operador: {exc}")

    def debit(self, **kw):
        return self._post("debit", **kw)

    def credit(self, **kw):
        return self._post("credit", **kw)

    def rollback(self, **kw):
        return self._post("rollback", **kw)


_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


def secret_env_prefix():
    return getattr(settings, "WALLET_SECRET_ENV_PREFIX", "SLOTFORGE_")


def looks_like_env_name(ref):
    return bool(_ENV_NAME.match(ref or ""))


def is_secret_env_ref(ref):
    """¿`ref` es el nombre de una variable de entorno que SÍ se puede leer como secreto?

    Solo las que llevan el prefijo (por defecto "SLOTFORGE_"): el valor resuelto se enseña
    en el panel, así que con cualquier nombre se podría leer DJANGO_SECRET_KEY o
    DATABASE_URL del servidor."""
    prefix = secret_env_prefix()
    return bool(prefix) and looks_like_env_name(ref) and ref.startswith(prefix) and ref in os.environ


def resolve_wallet_secret(operator):
    """
    Secreto HMAC del operador. `webhook_hmac_secret_ref` es preferentemente el NOMBRE
    de una variable de entorno con el prefijo de WALLET_SECRET_ENV_PREFIX que contiene el
    secreto (no se guarda el valor en la BD). Si no lo es, se usa el propio texto como
    secreto literal.
    """
    ref = (operator.webhook_hmac_secret_ref or "").strip()
    if not ref:
        return None
    return os.environ[ref] if is_secret_env_ref(ref) else ref


def get_wallet_client(operator):
    """
    Devuelve el cliente de billetera del operador según su `wallet_mode`.
    SEAMLESS exige `wallet_base_url` y un secreto resoluble; si falta algo, error claro.
    """
    if operator.wallet_mode == WalletMode.SEAMLESS:
        secret = resolve_wallet_secret(operator)
        if not operator.wallet_base_url or not secret:
            raise WalletError(
                "Operador en modo SEAMLESS sin wallet_base_url o secreto HMAC configurado."
            )
        return HttpWalletClient(operator, secret)
    return DemoWalletClient()
