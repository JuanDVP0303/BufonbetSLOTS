"""
S5: los giros de una misma GameSession deben serializarse (SELECT ... FOR UPDATE) y leer
el estado de free spins FRESCO, para que dos peticiones simultáneas no consuman la misma
tirada gratis dos veces.
"""
import threading
import types
import uuid

import pytest
from django.db import connection, connections
from rest_framework.test import APIClient

from app_game.models import GameSession
from app_wallet_integration.services import generate_api_key
from app_wallet_integration.tokens import make_session_token

from .conftest import make_internal_session, make_operator_session
from .factories import STOP_NOTHING, do_spin, make_fs_game, stops

ONE_FREE_SPIN = {"free_spins": {"remaining": 1, "multiplier": 1, "bet_amount": 10, "currency": "USD"}}


# --------------------------------------------------------------------------- #
# Lectura fresca (determinista, sin hilos: vale también en SQLite)
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["operator", "internal"])
def test_spin_rereads_session_state_instead_of_trusting_caller_object(kind):
    game = make_fs_game()
    gs = make_operator_session(game) if kind == "operator" else make_internal_session(game)
    stale = GameSession.objects.get(pk=gs.pk)
    stale.feature_state = ONE_FREE_SPIN  # lo que "vio" una petición antes de otra
    # En la BD la ronda ya se consumió (feature_state vacío).
    _spin, _outcome, meta = do_spin(stale, 10, stops(STOP_NOTHING))
    assert meta["in_free_spins"] is False


# --------------------------------------------------------------------------- #
# Concurrencia real por API (requiere PostgreSQL: SQLite ignora FOR UPDATE)
# --------------------------------------------------------------------------- #
needs_pg = pytest.mark.skipif(
    connection.vendor != "postgresql",
    reason="Necesita PostgreSQL (SLOT_TEST_PG_HOST): SQLite no soporta SELECT ... FOR UPDATE.",
)


def _patch_rng(monkeypatch, delay):
    """Cada motor construido usa un RNG guionizado que duerme `delay` s en su 1.ª parada,
    para que ambas peticiones lean el estado antes de que la otra lo escriba."""
    monkeypatch.setattr(
        "app_game.engine.secrets",
        types.SimpleNamespace(SystemRandom=lambda: stops(STOP_NOTHING, delay=delay)),
    )


def _embed_request(gs):
    token = make_session_token(gs)

    def call():
        client = APIClient()
        return client.post(
            "/api/v1/embed/spin/", {"bet_amount": 10}, format="json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )
    return call


def _play_request(gs):
    def call():
        client = APIClient()
        client.force_authenticate(user=gs.player_user)
        return client.post(
            "/api/v1/play/spin/", {"game_session": str(gs.id), "bet_amount": 10}, format="json"
        )
    return call


def _s2s_request(gs):
    raw_key, _ = generate_api_key(gs.player_session.operator, label="test")

    def call():
        client = APIClient()
        return client.post(
            "/api/v1/spin/",
            {"game_session": str(gs.id), "bet_amount": 10, "idempotency_key": f"t-{uuid.uuid4()}"},
            format="json", HTTP_AUTHORIZATION=f"Api-Key {raw_key}",
        )
    return call


@needs_pg
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("path", ["embed", "play", "s2s"])
def test_concurrent_spins_do_not_consume_the_same_free_spin(path, monkeypatch):
    game = make_fs_game()
    gs = make_internal_session(game) if path == "play" else make_operator_session(game)
    gs.feature_state = ONE_FREE_SPIN
    gs.save(update_fields=["feature_state"])
    request = {"embed": _embed_request, "play": _play_request, "s2s": _s2s_request}[path](gs)
    _patch_rng(monkeypatch, delay=0.5)

    barrier = threading.Barrier(2)
    results, errors = [], []

    def worker():
        try:
            barrier.wait()
            resp = request()
            results.append((resp.status_code, resp.json()))
        except Exception as exc:  # noqa: BLE001 - se reporta en la aserción
            errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert not errors, errors
    assert [code for code, _ in results] == [200, 200], results
    free_flags = sorted(body["in_free_spins"] for _, body in results)
    # Solo quedaba UNA tirada gratis: una petición la consume y la otra se cobra.
    assert free_flags == [False, True], results
    gs.refresh_from_db()
    assert "free_spins" not in (gs.feature_state or {})
