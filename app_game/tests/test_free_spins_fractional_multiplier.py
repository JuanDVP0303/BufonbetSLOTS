"""S17: el multiplicador de las tiradas gratis es un Decimal en la configuración, pero la
foto de la matemática lo guardaba con int(): un 1,5 se pagaba como x1 (y 2,5 como x2).

Ahora se aplica tal cual y el resultado se trunca a unidades menores, igual que el resto
de premios del motor (a favor de la casa).
"""
from decimal import Decimal

import pytest

from app_game.api import _spin_payload
from app_game.models import FreeSpinsFeature

from .factories import LINE_MULT, STOP_LINE_WIN, STOP_TRIGGER, do_spin, stops

pytestmark = pytest.mark.django_db


def _play_free_line_win(session, multiplier, bet=10):
    FreeSpinsFeature.objects.filter(game=session.game).update(multiplier=Decimal(multiplier))
    _spin, trigger, _meta = do_spin(session, bet, stops(STOP_TRIGGER))
    assert trigger.free_spins_triggered
    session.refresh_from_db()
    return do_spin(session, bet, stops(STOP_LINE_WIN))


@pytest.mark.parametrize(
    "multiplier, expected",
    [
        ("1.5", 75),   # 50 x 1,5
        ("1.25", 62),  # 50 x 1,25 = 62,5 -> 62 (se trunca)
        ("2", 100),
    ],
)
def test_fractional_free_spins_multiplier_is_paid(any_session, multiplier, expected):
    spin, outcome, meta = _play_free_line_win(any_session, multiplier)
    assert meta["in_free_spins"] is True
    assert LINE_MULT * 10 == 50
    assert outcome.total_win == expected
    assert isinstance(outcome.total_win, int) and isinstance(outcome.base_win, int)
    assert spin.win_amount == expected


def test_payload_sends_multiplier_as_number(any_session):
    _spin, outcome, meta = _play_free_line_win(any_session, "1.5")
    payload = _spin_payload(outcome, "USD", meta)
    assert payload["win_multiplier"] == 1.5
    assert isinstance(payload["win_multiplier"], float)
