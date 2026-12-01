"""La URL de la billetera seamless la escribe el propio operador (portal) o el master, y el
servidor le hace POST. Sin restricciones servía para que el servidor llamara a servicios
internos (127.0.0.1, red privada, metadatos de la nube): SSRF.

Ahora solo se admite http(s) hacia un host público, sin credenciales en la URL. Se
comprueba al guardar y otra vez antes de cada llamada (el DNS puede cambiar), y no se
siguen redirecciones. WALLET_ALLOW_PRIVATE_HOSTS=True lo permite (solo desarrollo local).
"""
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from app_accounts.models import Profile, Role
from app_wallet_integration.models import Operator, WalletMode
from app_wallet_integration.wallet import HttpWalletClient, WalletError

pytestmark = pytest.mark.django_db

PUBLIC_IP = "93.184.216.34"


@pytest.fixture
def fake_dns(monkeypatch):
    """Resolución controlada: nombre -> IP (sin red real en los tests)."""
    table = {"wallet.example.com": PUBLIC_IP, "interno.example.com": "10.1.2.3",
             "rebind.example.com": "127.0.0.1"}
    real = socket.getaddrinfo

    def getaddrinfo(host, port, *args, **kwargs):
        if host in table:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (table[host], port or 0))]
        return real(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return table


@pytest.fixture
def operator():
    return Operator.objects.create(name="Op", code="op-ssrf", wallet_mode=WalletMode.DEMO)


@pytest.fixture
def operator_client(operator):
    user = get_user_model().objects.create_user("op@test.local", "op@test.local", "x")
    Profile.objects.create(user=user, role=Role.OPERATOR, operator=operator)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def put_url(client, url, path="/api/v1/operator/me/wallet-config/"):
    return client.put(path, {"wallet_mode": "SEAMLESS", "wallet_base_url": url}, format="json")


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8010",
        "http://localhost:6379",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5/wallet",
        "http://192.168.1.10",
        "http://[::1]:8010",
        "http://[::ffff:127.0.0.1]",
        "http://0.0.0.0:8010",
        "http://interno.example.com",  # nombre que resuelve a IP privada
        "ftp://wallet.example.com",
        "https://usuario:clave@wallet.example.com",
    ],
)
def test_operator_cannot_point_wallet_to_internal_hosts(operator_client, operator, fake_dns, url):
    resp = put_url(operator_client, url)
    assert resp.status_code == 400, resp.content
    operator.refresh_from_db()
    assert operator.wallet_base_url == ""


def test_operator_can_use_public_https_wallet(operator_client, operator, fake_dns):
    resp = put_url(operator_client, "https://wallet.example.com/api")
    assert resp.status_code == 200, resp.content
    operator.refresh_from_db()
    assert operator.wallet_base_url == "https://wallet.example.com/api"


def test_master_view_applies_the_same_rule(operator, fake_dns):
    master = get_user_model().objects.create_superuser("m@test.local", "m@test.local", "x")
    client = APIClient()
    client.force_authenticate(user=master)
    resp = put_url(client, "http://127.0.0.1:8010", path=f"/api/v1/master/operators/{operator.code}/wallet-config/")
    assert resp.status_code == 400, resp.content


def _client(operator, url):
    operator.wallet_base_url = url  # p. ej. un valor antiguo guardado antes de la regla
    return HttpWalletClient(operator, "secreto")


def _debit(client):
    return client.debit(external_player_id="p1", amount=10, currency="USD", idempotency_key="k1", reference="r1")


def test_client_refuses_internal_host_before_connecting(operator, fake_dns, monkeypatch):
    def no_network(*_a, **_k):
        raise AssertionError("no debía conectarse")

    monkeypatch.setattr("urllib.request.OpenerDirector.open", no_network)
    for url in ("http://127.0.0.1:9", "http://rebind.example.com"):
        with pytest.raises(WalletError):
            _debit(_client(operator, url))


class _Handler(BaseHTTPRequestHandler):
    hits: list = []

    def do_GET(self):  # noqa: N802  (urllib convierte el POST en GET al seguir un 303)
        _Handler.hits.append(self.path)
        self.send_response(200)
        self.end_headers()

    def do_POST(self):  # noqa: N802
        _Handler.hits.append(self.path)
        if self.path.startswith("/redirige"):
            self.send_response(303)
            self.send_header("Location", "/secreto/")
            self.end_headers()
            return
        body = b'{"status": "CONFIRMED", "balance": 1}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_a):
        pass


@pytest.fixture
def local_wallet():
    _Handler.hits = []
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_private_hosts_allowed_only_with_the_switch(operator, local_wallet, settings):
    settings.WALLET_ALLOW_PRIVATE_HOSTS = True
    assert _debit(_client(operator, local_wallet))["status"] == "CONFIRMED"
    assert _Handler.hits == ["/slotforge/wallet/debit/"]


def test_redirects_are_not_followed(operator, local_wallet, settings):
    settings.WALLET_ALLOW_PRIVATE_HOSTS = True
    with pytest.raises(WalletError):
        _debit(_client(operator, f"{local_wallet}/redirige"))
    assert _Handler.hits == ["/redirige/slotforge/wallet/debit/"]  # el destino nunca se pidió
