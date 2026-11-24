"""
S2: el premio de un tiro no supera `max_win_multiplier x apuesta`. Si se recorta, queda
marcado en el resultado (respuesta y auditoría).
"""
import random
import types
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from app_game.api import _spin_payload
from app_game.engine import LINES, WAYS, JackpotSpec, SlotEngine
from app_wallet_integration.models import PlayerSession
from app_wallet_integration.tokens import make_session_token

from .conftest import START_BALANCE, make_operator_session
from .factories import LINE_MULT, STOP_LINE_WIN, do_spin, make_fs_game, stops


def _engine(*, cap, mult=50, win_mode=LINES, jackpot=None):
    """Bandas de un solo símbolo: TODOS los tiros pagan `mult x apuesta` (1 línea)."""
    return SlotEngine(
        reels=[["A"] * 3] * 3, rows=3, cols=3,
        paytable={("A", 3): Decimal(mult)},
        paylines=[[1, 1, 1]] if win_mode == LINES else None,
        win_mode=win_mode, ways_divisor=1 if win_mode == WAYS else None,
        max_win_multiplier=cap, jackpot=jackpot, rng=random.Random(1),
    )


def test_win_above_cap_is_clipped_and_flagged():
    out = _engine(cap=20).spin(100)
    assert out.base_win == 20 * 100
    assert out.total_win == 20 * 100
    assert out.max_win_capped is True
    marker = [w for w in out.winning_lines_json() if w.get("type") == "MAX_WIN_CAP"]
    assert marker == [{"type": "MAX_WIN_CAP", "cap": 2000, "uncapped": 5000}]


def test_win_below_cap_is_untouched():
    out = _engine(cap=100).spin(100)
    assert out.total_win == 50 * 100
    assert out.max_win_capped is False
    assert not [w for w in out.winning_lines_json() if w.get("type") == "MAX_WIN_CAP"]


def test_no_cap_when_not_configured():
    out = _engine(cap=None).spin(100)
    assert out.total_win == 50 * 100
    assert out.max_win_capped is False


def test_cap_applies_after_free_spins_multiplier():
    # 10x apuesta x3 del multiplicador de la ronda = 30x  -> recortado a 20x.
    out = _engine(cap=20, mult=10).spin(100, win_multiplier=3)
    assert out.base_win == 20 * 100
    assert out.max_win_capped is True


def test_cap_applies_in_ways_mode():
    # 3x3 de "A" en WAYS: 27 formas x 50 x apuesta (divisor 1) -> muy por encima de 20x.
    out = _engine(cap=20, win_mode=WAYS).spin(100)
    assert out.base_win == 20 * 100
    assert out.max_win_capped is True


def test_jackpot_is_not_capped():
    jp = JackpotSpec(is_active=True, probability=Decimal("1"), award_amount=777)
    out = _engine(cap=20, jackpot=jp).spin(100)
    assert out.base_win == 20 * 100
    assert out.jackpot_win == 777
    assert out.total_win == 20 * 100 + 777


@pytest.mark.django_db
def test_service_uses_game_max_win_multiplier_and_reports_it():
    game = make_fs_game(max_win_multiplier=2)  # A-A-A paga 5x: debe quedarse en 2x
    gs = make_operator_session(game)
    spin, outcome, meta = do_spin(gs, 10, stops(STOP_LINE_WIN))
    assert LINE_MULT * 10 > 2 * 10
    assert spin.win_amount == 2 * 10
    assert _spin_payload(outcome, "USD", meta)["max_win_capped"] is True
    assert {"type": "MAX_WIN_CAP", "cap": 20, "uncapped": 50} in spin.winning_lines


@pytest.mark.django_db
def test_embed_credits_the_capped_amount(monkeypatch):
    game = make_fs_game(max_win_multiplier=2)
    gs = make_operator_session(game)
    monkeypatch.setattr(
        "app_game.engine.secrets", types.SimpleNamespace(SystemRandom=lambda: stops(STOP_LINE_WIN))
    )
    resp = APIClient().post(
        "/api/v1/embed/spin/", {"bet_amount": 10}, format="json",
        HTTP_AUTHORIZATION=f"Bearer {make_session_token(gs)}",
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["total_win"] == 20
    assert body["max_win_capped"] is True
    assert PlayerSession.objects.get(pk=gs.player_session_id).demo_balance == START_BALANCE - 10 + 20
