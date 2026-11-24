"""
S1: las tiradas gratis deben pagarse con la apuesta (y moneda) de la tirada que las
ACTIVÓ, nunca con la apuesta que envíe el cliente durante la ronda.
"""
import pytest
from django.core.exceptions import ValidationError

from app_game.models import FreeSpinsFeature

from .factories import (
    LINE_MULT,
    MIN_BET,
    STOP_LINE_WIN,
    STOP_TRIGGER,
    do_spin,
    stops,
)

pytestmark = pytest.mark.django_db


def _trigger(session, bet):
    _spin, outcome, _meta = do_spin(session, bet, stops(STOP_TRIGGER))
    assert outcome.free_spins_triggered
    session.refresh_from_db()
    return session.feature_state["free_spins"]


def test_free_spins_pay_with_trigger_bet_not_client_bet(any_session):
    trigger_bet = 10
    _trigger(any_session, trigger_bet)

    # El cliente pide una apuesta 100 veces mayor durante la ronda gratis.
    spin, outcome, meta = do_spin(any_session, 1000, stops(STOP_LINE_WIN))
    assert meta["in_free_spins"] is True
    assert meta["bet_amount"] == trigger_bet
    assert spin.bet_amount == trigger_bet
    assert outcome.total_win == LINE_MULT * trigger_bet


def test_client_bet_is_ignored_even_if_out_of_range(any_session):
    _trigger(any_session, 100)
    # Fuera del rango [10, 10000]: en una tirada gratis no debe ni validarse.
    spin, outcome, meta = do_spin(any_session, 999_999, stops(STOP_LINE_WIN))
    assert meta["in_free_spins"] is True
    assert spin.bet_amount == 100
    assert outcome.total_win == LINE_MULT * 100


def test_trigger_stores_bet_and_currency(any_session):
    fs = _trigger(any_session, 100)
    assert fs["bet_amount"] == 100
    assert fs["currency"] == "USD"
    assert fs["remaining"] == 2


def test_retrigger_keeps_original_bet(any_session):
    FreeSpinsFeature.objects.filter(game=any_session.game).update(retrigger=True)
    _trigger(any_session, 10)

    # Tirada gratis que vuelve a sacar 3 scatters, pidiendo otra apuesta.
    _spin, outcome, meta = do_spin(any_session, 1000, stops(STOP_TRIGGER))
    assert meta["in_free_spins"] is True
    any_session.refresh_from_db()
    fs = any_session.feature_state["free_spins"]
    assert fs["remaining"] == 2 - 1 + 2
    assert fs["bet_amount"] == 10


def test_legacy_round_without_stored_bet_uses_min_bet(any_session):
    # Ronda iniciada antes del cambio: no guarda la apuesta de activación.
    any_session.feature_state = {"free_spins": {"remaining": 1, "multiplier": 1}}
    any_session.save(update_fields=["feature_state"])
    spin, outcome, meta = do_spin(any_session, 1000, stops(STOP_LINE_WIN))
    assert meta["in_free_spins"] is True
    assert spin.bet_amount == MIN_BET
    assert outcome.total_win == LINE_MULT * MIN_BET


def test_round_from_other_currency_is_rejected(any_session):
    any_session.feature_state = {
        "free_spins": {"remaining": 1, "multiplier": 1, "bet_amount": 10, "currency": "EUR"}
    }
    any_session.save(update_fields=["feature_state"])
    with pytest.raises(ValidationError):
        do_spin(any_session, 10, stops(STOP_LINE_WIN))
