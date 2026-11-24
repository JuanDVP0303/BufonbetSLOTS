"""
S3: una apuesta PAGADA debe ser uno de los niveles configurados (bet_levels) del perfil
de la moneda, no solo estar dentro de [min_bet, max_bet].
"""
import pytest
from django.core.exceptions import ValidationError
from rest_framework.test import APIClient

from app_game.models import GameBetProfile
from app_wallet_integration.tokens import make_session_token

from .factories import BET_LEVELS, MIN_BET, STOP_NOTHING, do_spin, stops

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("bet", BET_LEVELS)
def test_configured_levels_are_accepted(any_session, bet):
    spin, _outcome, _meta = do_spin(any_session, bet, stops(STOP_NOTHING))
    assert spin.bet_amount == bet


@pytest.mark.parametrize("bet", [50, 999, 10_000])
def test_bet_in_range_but_not_a_level_is_rejected(any_session, bet):
    with pytest.raises(ValidationError, match="no es un nivel"):
        do_spin(any_session, bet, stops(STOP_NOTHING))


def test_default_bet_is_accepted_even_if_missing_from_levels(any_session):
    # Perfil incoherente (el builder no lo impide): el cliente arranca con default_bet.
    GameBetProfile.objects.filter(game=any_session.game).update(bet_levels=[100, 1000])
    spin, _outcome, _meta = do_spin(any_session, MIN_BET, stops(STOP_NOTHING))
    assert spin.bet_amount == MIN_BET


def test_without_levels_any_bet_in_range_is_accepted(any_session):
    GameBetProfile.objects.filter(game=any_session.game).update(bet_levels=[])
    spin, _outcome, _meta = do_spin(any_session, 55, stops(STOP_NOTHING))
    assert spin.bet_amount == 55


def test_embed_rejects_non_level_bet_with_400(operator_session):
    resp = APIClient().post(
        "/api/v1/embed/spin/", {"bet_amount": 50}, format="json",
        HTTP_AUTHORIZATION=f"Bearer {make_session_token(operator_session)}",
    )
    assert resp.status_code == 400
    assert "no es un nivel" in resp.json()["detail"]
