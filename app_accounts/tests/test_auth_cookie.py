"""S12: el JWT de las cuentas (master, operador, jugador interno) se devolvía en el JSON y el
frontend lo guardaba en localStorage, donde cualquier XSS lo puede leer y llevárselo.

Ahora va en una cookie HttpOnly (JavaScript no la ve), SameSite=Strict y limitada a /api/.
Como *.gangabet.mx es el "mismo sitio" para SameSite, las peticiones que cambian algo y se
autentican por cookie exigen además la cabecera X-Requested-With (un formulario de otro
sitio no puede ponerla y, con CORS cerrado, un fetch de otro origen tampoco).
"""
import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

pytestmark = pytest.mark.django_db

PASSWORD = "Un4-clave-larga!"
XHR = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


@pytest.fixture
def user():
    return get_user_model().objects.create_user("p@test.local", "p@test.local", PASSWORD)


def _login(client, email="p@test.local", password=PASSWORD):
    return client.post("/api/v1/auth/login/", {"email": email, "password": password}, format="json", **XHR)


def test_login_sets_httponly_cookie_and_no_token_in_body(user):
    client = APIClient()
    resp = _login(client)
    assert resp.status_code == 200, resp.content
    assert "tokens" not in resp.json() and "access" not in resp.content.decode()
    cookie = resp.cookies[settings.AUTH_COOKIE_NAME]
    assert cookie.value
    assert cookie["httponly"] is True
    assert cookie["samesite"] == "Strict"
    assert cookie["path"] == "/api/"


def test_register_sets_cookie_too():
    resp = APIClient().post(
        "/api/v1/auth/register/", {"email": "n@test.local", "password": PASSWORD}, format="json", **XHR
    )
    assert resp.status_code == 201, resp.content
    assert "tokens" not in resp.json()
    assert resp.cookies[settings.AUTH_COOKIE_NAME].value


def test_cookie_authenticates_reads(user):
    client = APIClient()
    _login(client)
    me = client.get("/api/v1/auth/me/")
    assert me.status_code == 200, me.content
    assert me.json()["email"] == "p@test.local"


def test_unsafe_request_by_cookie_needs_xhr_header(user):
    client = APIClient()
    _login(client)
    # Sin la cabecera (lo que mandaría un formulario de otra web): rechazado.
    assert client.post("/api/v1/auth/logout/", {}, format="json").status_code == 403
    # Con la cabecera: cierra la sesión y borra la cookie.
    out = client.post("/api/v1/auth/logout/", {}, format="json", **XHR)
    assert out.status_code == 204
    assert out.cookies[settings.AUTH_COOKIE_NAME].value == ""
    assert client.get("/api/v1/auth/me/").status_code == 401


def test_bearer_header_still_works_for_api_clients(user):
    access = str(RefreshToken.for_user(user).access_token)
    resp = APIClient().get("/api/v1/auth/me/", HTTP_AUTHORIZATION=f"Bearer {access}")
    assert resp.status_code == 200


def test_cookie_is_secure_in_production_settings():
    import subprocess
    import sys
    from pathlib import Path

    env = {"DJANGO_SKIP_DOTENV": "1", "DJANGO_SECRET_KEY": "k" * 64, "DJANGO_ALLOWED_HOSTS": "x.test",
           "PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.run(
        [sys.executable, "-c", "import config.settings.production as s; print(s.AUTH_COOKIE_SECURE)"],
        cwd=Path(__file__).resolve().parents[2], env=env, capture_output=True, text=True, timeout=60,
    )
    assert proc.stdout.strip() == "True", proc.stderr
