"""La referencia del secreto HMAC es el NOMBRE de una variable de entorno del servidor, y el
panel enseña el valor resuelto (al master para copiarlo y al operador para verificar firmas).
Con cualquier nombre, poner `DJANGO_SECRET_KEY` o `DATABASE_URL` revelaba ese secreto del
servidor en el panel. Ahora solo se leen variables con el prefijo WALLET_SECRET_ENV_PREFIX
("SLOTFORGE_", el que ya sugiere el panel).
"""
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from app_accounts.models import Profile, Role
from app_wallet_integration.models import Operator, WalletMode
from app_wallet_integration.wallet import resolve_wallet_secret

pytestmark = pytest.mark.django_db

SERVER_SECRET = "clave-del-servidor-que-no-debe-salir"


@pytest.fixture
def operator():
    return Operator.objects.create(name="Op", code="op-hmac", wallet_mode=WalletMode.SEAMLESS)


@pytest.fixture
def master_client():
    master = get_user_model().objects.create_superuser("m@test.local", "m@test.local", "x")
    client = APIClient()
    client.force_authenticate(user=master)
    return client


def test_server_env_vars_are_not_resolved(operator, master_client, monkeypatch):
    monkeypatch.setenv("DJANGO_SECRET_KEY", SERVER_SECRET)
    operator.webhook_hmac_secret_ref = "DJANGO_SECRET_KEY"  # p. ej. guardado antes de la regla
    operator.save()

    assert resolve_wallet_secret(operator) != SERVER_SECRET
    master_view = master_client.get(f"/api/v1/master/operators/{operator.code}/webhook-secret/")
    assert SERVER_SECRET not in master_view.content.decode()

    user = get_user_model().objects.create_user("op@test.local", "op@test.local", "x")
    Profile.objects.create(user=user, role=Role.OPERATOR, operator=operator)
    op_client = APIClient()
    op_client.force_authenticate(user=user)
    assert SERVER_SECRET not in op_client.get("/api/v1/operator/me/webhook-secret/").content.decode()


def test_prefixed_env_var_is_resolved(operator, monkeypatch):
    monkeypatch.setenv("SLOTFORGE_WEBHOOK_SECRET", "hmac-del-operador")
    operator.webhook_hmac_secret_ref = "SLOTFORGE_WEBHOOK_SECRET"
    operator.save()
    assert resolve_wallet_secret(operator) == "hmac-del-operador"


@pytest.mark.parametrize("ref", ["DATABASE_URL", "DJANGO_SECRET_KEY", "CACHE_URL", "PATH"])
def test_master_cannot_save_unprefixed_env_var_name(operator, master_client, ref):
    resp = master_client.put(
        f"/api/v1/master/operators/{operator.code}/webhook-secret/", {"ref": ref}, format="json"
    )
    assert resp.status_code == 400, resp.content
    assert "SLOTFORGE_" in resp.content.decode()
    operator.refresh_from_db()
    assert operator.webhook_hmac_secret_ref == ""


@pytest.mark.parametrize("ref", ["SLOTFORGE_GANGABET", "un-Secreto-Literal-Largo-8f3a9c"])
def test_master_can_save_prefixed_name_or_literal(operator, master_client, ref):
    resp = master_client.put(
        f"/api/v1/master/operators/{operator.code}/webhook-secret/", {"ref": ref}, format="json"
    )
    assert resp.status_code == 200, resp.content
