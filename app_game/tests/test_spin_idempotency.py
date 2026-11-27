"""
Un reintento con la MISMA idempotency_key no debe girar otra vez: devuelve la tirada ya
registrada (marcada como repetida) sin volver a cobrar ni a pagar. Antes, con el débito
ya confirmado, el motor giraba de nuevo y creaba otra tirada sin cobro: en el iframe
seamless, donde la clave la manda el cliente, eso eran giros gratis con dinero real.
"""
import pytest
from rest_framework.test import APIClient

from app_game.models import Spin
from app_wallet_integration.models import TransactionType, WalletTransaction
from app_wallet_integration.services import generate_api_key
from app_wallet_integration.tokens import make_session_token

from .conftest import START_BALANCE
from .factories import LINE_MULT, STOP_LINE_WIN, STOP_NOTHING, STOP_TRIGGER, stops
from .test_session_locking import ONE_FREE_SPIN

pytestmark = pytest.mark.django_db

KEY = "retry-abc-123"


def _rng_sequence(monkeypatch, *stop_list):
    """Cada motor construido recibe las paradas siguientes de la lista."""
    import types

    queue = list(stop_list)
    monkeypatch.setattr(
        "app_game.engine.secrets",
        types.SimpleNamespace(SystemRandom=lambda: stops(queue.pop(0))),
    )


def _s2s(gs, raw_key):
    return APIClient().post(
        "/api/v1/spin/", {"game_session": str(gs.id), "bet_amount": 10, "idempotency_key": KEY},
        format="json", HTTP_AUTHORIZATION=f"Api-Key {raw_key}",
    )


def test_s2s_retry_returns_the_same_spin_without_charging_again(operator_session, monkeypatch):
    _rng_sequence(monkeypatch, STOP_LINE_WIN, STOP_NOTHING)
    raw_key, _ = generate_api_key(operator_session.player_session.operator, label="t")

    first = _s2s(operator_session, raw_key)
    second = _s2s(operator_session, raw_key)

    assert first.status_code == second.status_code == 200
    assert second.json()["spin_id"] == first.json()["spin_id"]
    assert second.json()["total_win"] == first.json()["total_win"] == 10 * LINE_MULT
    assert second.json()["matrix"] == first.json()["matrix"]
    assert second.json()["replayed"] is True and first.json()["replayed"] is False
    assert Spin.objects.filter(game_session=operator_session).count() == 1
    assert WalletTransaction.objects.filter(type=TransactionType.DEBIT).count() == 1
    assert WalletTransaction.objects.filter(type=TransactionType.CREDIT).count() == 1


def test_embed_retry_does_not_charge_or_pay_twice(operator_session, monkeypatch):
    _rng_sequence(monkeypatch, STOP_LINE_WIN, STOP_LINE_WIN)
    token = make_session_token(operator_session)

    def spin():
        return APIClient().post(
            "/api/v1/embed/spin/", {"bet_amount": 10, "idempotency_key": KEY}, format="json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

    first, second = spin(), spin()

    assert first.status_code == second.status_code == 200
    assert second.json()["spin_id"] == first.json()["spin_id"]
    expected = START_BALANCE - 10 + 10 * LINE_MULT
    assert first.json()["balance"] == second.json()["balance"] == expected
    ps = operator_session.player_session
    ps.refresh_from_db()
    assert ps.demo_balance == expected


def test_retry_of_a_free_spin_does_not_consume_another(operator_session, monkeypatch):
    operator_session.feature_state = {"free_spins": {**ONE_FREE_SPIN["free_spins"], "remaining": 2}}
    operator_session.save(update_fields=["feature_state"])
    _rng_sequence(monkeypatch, STOP_NOTHING, STOP_TRIGGER)
    raw_key, _ = generate_api_key(operator_session.player_session.operator, label="t")

    first, second = _s2s(operator_session, raw_key), _s2s(operator_session, raw_key)

    assert second.json()["spin_id"] == first.json()["spin_id"]
    assert second.json()["in_free_spins"] is True
    operator_session.refresh_from_db()
    assert operator_session.feature_state["free_spins"]["remaining"] == 1


def test_key_already_used_in_another_session_is_rejected(operator_session, monkeypatch):
    from app_game.models import GameSession

    _rng_sequence(monkeypatch, STOP_NOTHING, STOP_LINE_WIN)
    raw_key, _ = generate_api_key(operator_session.player_session.operator, label="t")
    assert _s2s(operator_session, raw_key).status_code == 200
    # Otra sesión del mismo jugador (relanzamiento) reutiliza la clave ya cobrada.
    other = GameSession.objects.create(
        game=operator_session.game, player_session=operator_session.player_session,
        currency="USD", is_open=True,
    )

    resp = _s2s(other, raw_key)

    assert resp.status_code == 400
    assert not Spin.objects.filter(game_session=other).exists()
