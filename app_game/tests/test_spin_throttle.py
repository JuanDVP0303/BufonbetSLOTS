"""
S4: los tres caminos de giro limitan la frecuencia POR SESIÓN DE JUEGO. Un bot (o un
cliente manipulado) no puede lanzar giros sin pausa sobre una misma sesión; el resto de
sesiones, incluso del mismo operador, no se ven afectadas.
"""
import uuid

import pytest
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

from app_wallet_integration.services import generate_api_key
from app_wallet_integration.tokens import make_session_token

from .conftest import make_internal_session, make_operator_session
from .factories import make_fs_game

pytestmark = pytest.mark.django_db

TWO_PER_MINUTE = override_settings(
    SLOT_THROTTLE_RATES={"spin": "2/m", "login_ip": None, "login_account": None, "register_ip": None}
)


@pytest.fixture(autouse=True)
def _clean_cache():
    cache.clear()
    yield
    cache.clear()


def _embed(gs):
    token = make_session_token(gs)
    return lambda: APIClient().post(
        "/api/v1/embed/spin/", {"bet_amount": 10}, format="json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )


def _play(gs):
    def call():
        client = APIClient()
        client.force_authenticate(user=gs.player_user)
        return client.post(
            "/api/v1/play/spin/", {"game_session": str(gs.id), "bet_amount": 10}, format="json"
        )
    return call


def _s2s(gs, raw_key=None):
    raw_key = raw_key or generate_api_key(gs.player_session.operator, label="t")[0]
    return lambda: APIClient().post(
        "/api/v1/spin/",
        {"game_session": str(gs.id), "bet_amount": 10, "idempotency_key": f"t-{uuid.uuid4()}"},
        format="json", HTTP_AUTHORIZATION=f"Api-Key {raw_key}",
    )


@TWO_PER_MINUTE
@pytest.mark.parametrize("path", ["embed", "play", "s2s"])
def test_spins_over_the_rate_get_429(path):
    game = make_fs_game()
    gs = make_internal_session(game) if path == "play" else make_operator_session(game)
    call = {"embed": _embed, "play": _play, "s2s": _s2s}[path](gs)

    codes = [call().status_code for _ in range(3)]

    assert codes == [200, 200, 429]


@TWO_PER_MINUTE
def test_rate_is_per_game_session_not_per_operator():
    game = make_fs_game()
    gs_a = make_operator_session(game)
    gs_b = gs_a.__class__.objects.create(
        game=game, player_session=gs_a.player_session, currency="USD", is_open=True
    )
    raw_key, _ = generate_api_key(gs_a.player_session.operator, label="t")
    spin_a, spin_b = _s2s(gs_a, raw_key), _s2s(gs_b, raw_key)

    assert [spin_a().status_code for _ in range(3)] == [200, 200, 429]
    # La otra sesión del MISMO operador sigue girando con normalidad.
    assert spin_b().status_code == 200


@TWO_PER_MINUTE
def test_throttled_spin_does_not_touch_balance():
    game = make_fs_game()
    gs = make_operator_session(game)
    call = _embed(gs)
    call(), call()
    ps = gs.player_session
    ps.refresh_from_db()
    before = ps.demo_balance

    resp = call()

    assert resp.status_code == 429
    assert "Retry-After" in resp.headers
    ps.refresh_from_db()
    assert ps.demo_balance == before


class _BrokenCache:
    def get(self, *_a, **_kw):
        raise ConnectionError("redis caído")

    set = get


@TWO_PER_MINUTE
def test_spin_is_allowed_when_the_throttle_cache_is_down(monkeypatch):
    from common.throttles import SpinSessionThrottle

    monkeypatch.setattr(SpinSessionThrottle, "cache", _BrokenCache())
    gs = make_operator_session(make_fs_game())
    call = _embed(gs)

    assert [call().status_code for _ in range(3)] == [200, 200, 200]
