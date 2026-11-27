"""
S4: el login y el registro limitan los intentos. El login cuenta por IP y también por
cuenta, para frenar la fuerza bruta aunque venga repartida entre muchas IPs.
"""
import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db

RATES = {"spin": None, "login_ip": "3/m", "login_account": "2/m", "register_ip": "2/h"}


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


def _login(email, password, ip="10.0.0.1"):
    return APIClient().post(
        "/api/v1/auth/login/", {"email": email, "password": password}, format="json",
        REMOTE_ADDR=ip, HTTP_X_FORWARDED_FOR=ip,
    )


@override_settings(SLOT_THROTTLE_RATES=RATES)
def test_login_is_limited_per_account_across_ips():
    get_user_model().objects.create_user(username="victim@test.local", email="victim@test.local", password="good-pass-123")

    codes = [_login("victim@test.local", "wrong", ip=f"10.0.0.{i}").status_code for i in range(1, 4)]

    assert codes == [401, 401, 429]
    # Ni siquiera la contraseña correcta entra mientras dura el bloqueo.
    assert _login("VICTIM@test.local", "good-pass-123", ip="10.0.0.9").status_code == 429


@override_settings(SLOT_THROTTLE_RATES=RATES)
def test_login_is_limited_per_ip_across_accounts():
    codes = [_login(f"user{i}@test.local", "wrong").status_code for i in range(4)]

    assert codes == [401, 401, 401, 429]
    # Otra IP no está afectada.
    assert _login("other@test.local", "wrong", ip="10.0.0.200").status_code == 401


@override_settings(SLOT_THROTTLE_RATES=RATES)
def test_register_is_limited_per_ip():
    def register(i):
        return APIClient().post(
            "/api/v1/auth/register/",
            {"email": f"new{i}@test.local", "password": "Un4-clave-larga!"}, format="json",
            REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="10.0.0.1",
        ).status_code

    assert [register(i) for i in range(3)] == [201, 201, 429]
