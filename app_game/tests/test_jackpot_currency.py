"""
S13: el drop jackpot tiene un premio fijo en unidades menores de SU moneda. Pagarlo en
una sesión de otra moneda sería pagar otra cantidad (10.000 céntimos de USD no son 10.000
unidades menores de COP ni de KWD). Solo se sortea y paga en la moneda configurada.
"""
from decimal import Decimal

import pytest

from app_game.models import DropJackpot

from .factories import LINE_MULT, STOP_LINE_WIN, do_spin, stops

pytestmark = pytest.mark.django_db

AWARD = 50_000


def _always_jackpot(game, currency):
    DropJackpot.objects.create(
        game=game, is_active=True, trigger_probability=Decimal("1"), award_amount=AWARD,
        currency=currency,
    )


def test_jackpot_in_another_currency_is_not_paid(any_session):
    _always_jackpot(any_session.game, "EUR")  # la sesión juega en USD

    _spin, outcome, _meta = do_spin(any_session, 10, stops(STOP_LINE_WIN))

    assert outcome.jackpot_triggered is False
    assert outcome.jackpot_win == 0
    assert outcome.total_win == 10 * LINE_MULT


def test_jackpot_in_the_session_currency_is_paid(any_session):
    _always_jackpot(any_session.game, "usd")  # sin distinguir mayúsculas

    _spin, outcome, _meta = do_spin(any_session, 10, stops(STOP_LINE_WIN))

    assert outcome.jackpot_triggered is True
    assert outcome.total_win == 10 * LINE_MULT + AWARD
