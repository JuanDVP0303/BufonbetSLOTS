"""AUTH_PASSWORD_VALIDATORS estaba configurado pero no se aplicaba: el registro y las cuentas
de operador aceptaban "123456" o "password" (solo se pedían 6 caracteres)."""
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from app_accounts.models import Profile, Role
from app_wallet_integration.models import Operator, WalletMode

pytestmark = pytest.mark.django_db

WEAK = ["123456", "12345678", "password", "qwertyuiop"]
STRONG = "Un4-clave-larga!"


@pytest.mark.parametrize("password", WEAK)
def test_register_rejects_weak_password(password):
    resp = APIClient().post(
        "/api/v1/auth/register/", {"email": "nuevo@test.local", "password": password}, format="json"
    )
    assert resp.status_code == 400, resp.content
    assert "password" in resp.json()
    assert not get_user_model().objects.filter(email="nuevo@test.local").exists()


def test_register_accepts_strong_password():
    resp = APIClient().post(
        "/api/v1/auth/register/", {"email": "nuevo@test.local", "password": STRONG}, format="json"
    )
    assert resp.status_code == 201, resp.content


@pytest.fixture
def master_client():
    master = get_user_model().objects.create_superuser("m@test.local", "m@test.local", "x")
    client = APIClient()
    client.force_authenticate(user=master)
    return client


@pytest.fixture
def operator():
    return Operator.objects.create(name="Op", code="op-pw", wallet_mode=WalletMode.DEMO)


@pytest.mark.parametrize("password", WEAK)
def test_operator_account_rejects_weak_password(master_client, operator, password):
    resp = master_client.post(
        f"/api/v1/master/operators/{operator.code}/users/",
        {"email": "op@test.local", "password": password}, format="json",
    )
    assert resp.status_code == 400, resp.content
    assert not get_user_model().objects.filter(email="op@test.local").exists()


def test_operator_password_change_rejects_weak_password(master_client, operator):
    user = get_user_model().objects.create_user("op@test.local", "op@test.local", STRONG)
    Profile.objects.create(user=user, role=Role.OPERATOR, operator=operator)
    url = f"/api/v1/master/operators/{operator.code}/users/{user.id}/password/"

    assert master_client.post(url, {"password": "123456"}, format="json").status_code == 400
    user.refresh_from_db()
    assert user.check_password(STRONG)

    assert master_client.post(url, {"password": "Otra-clave-larga-9"}, format="json").status_code in (200, 204)
