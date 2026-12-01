"""S15: la firma HMAC de las llamadas a la billetera del operador no llevaba marca de
tiempo: una petición capturada (debit/credit/rollback) se podía reenviar cuando fuera.

Ahora: `X-SlotForge-Signature: t=<unix>,v1=<hex>` con v1 = HMAC-SHA256(secreto, "<t>.<body>").
El operador rechaza firmas de más de 5 minutos (verify_signature es la referencia).
"""
import hashlib
import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app_wallet_integration.models import Operator, WalletMode
from app_wallet_integration.wallet import HttpWalletClient, verify_signature

pytestmark = pytest.mark.django_db

SECRET = "secreto-compartido-de-prueba"


class _Capture(BaseHTTPRequestHandler):
    seen: list = []

    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers["Content-Length"]))
        _Capture.seen.append((self.headers, body))  # búsqueda sin distinguir mayúsculas
        out = b'{"status": "CONFIRMED", "balance": 5}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *_a):
        pass


@pytest.fixture
def captured_call(settings):
    settings.WALLET_ALLOW_PRIVATE_HOSTS = True
    _Capture.seen = []
    server = HTTPServer(("127.0.0.1", 0), _Capture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    op = Operator.objects.create(
        name="Op", code="op-hmac-ts", wallet_mode=WalletMode.SEAMLESS,
        wallet_base_url=f"http://127.0.0.1:{server.server_port}",
    )
    HttpWalletClient(op, SECRET).debit(
        external_player_id="p1", amount=10, currency="USD", idempotency_key="k1", reference="r1"
    )
    server.shutdown()
    headers, body = _Capture.seen[0]
    return headers, body


def _parse(header):
    return dict(part.split("=", 1) for part in header.split(","))


def test_signature_carries_timestamp_and_signs_it(captured_call):
    headers, body = captured_call
    parts = _parse(headers["X-SlotForge-Signature"])
    ts = int(parts["t"])
    assert abs(ts - time.time()) < 5
    expected = hmac.new(SECRET.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert parts["v1"] == expected
    assert json.loads(body)["idempotency_key"] == "k1"


def test_reference_verifier_accepts_fresh_and_rejects_tampered_or_old(captured_call):
    headers, body = captured_call
    header = headers["X-SlotForge-Signature"]
    ts = int(_parse(header)["t"])

    assert verify_signature(SECRET, header, body)
    assert not verify_signature("otro-secreto", header, body)
    assert not verify_signature(SECRET, header, body.replace(b'"amount":10', b'"amount":99'))
    # La misma petición reenviada 6 minutos después: fuera de la ventana de 5.
    assert not verify_signature(SECRET, header, body, now=ts + 360)
    assert verify_signature(SECRET, header, body, now=ts + 290)
    # La firma antigua (solo el body, sin marca de tiempo) ya no vale.
    old_style = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert not verify_signature(SECRET, old_style, body)


def test_legacy_switch_keeps_old_format_until_operator_migrates(settings):
    """Transición: con WALLET_LEGACY_SIGNATURE se firma como antes (HMAC del body), para no
    romper a un operador que aún verifica el formato antiguo. Por defecto, apagado."""
    from app_wallet_integration.wallet import signature_header

    body = b'{"amount":10}'
    assert signature_header(SECRET.encode(), body).startswith("t=")
    settings.WALLET_LEGACY_SIGNATURE = True
    assert signature_header(SECRET.encode(), body) == hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
