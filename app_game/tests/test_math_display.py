"""
S14: lo que se ENSEÑA al jugador (paytable del '?', líneas y rejilla del iframe) es la
matemática que se juega: la foto congelada de la versión vigente, no una edición en vivo
sin publicar.
"""
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from app_game.models import Payline, SymbolPayout
from app_wallet_integration.tokens import make_session_token

from .factories import LINE_MULT, STOP_LINE_WIN, do_spin, stops

pytestmark = pytest.mark.django_db


def _embed_state(gs):
    resp = APIClient().get("/api/v1/embed/state/", HTTP_AUTHORIZATION=f"Bearer {make_session_token(gs)}")
    assert resp.status_code == 200, resp.content
    return resp.json()


def _a_payouts(body):
    row = next(r for r in body["paytable"]["symbols"] if r["code"] == "A")
    return [p["multiplier"] for p in row["payouts"]]


def test_paytable_shows_the_frozen_version_not_unpublished_edits(operator_session):
    do_spin(operator_session, 10, stops(STOP_LINE_WIN))  # congela v1
    SymbolPayout.objects.update(multiplier=Decimal("50"))
    Payline.objects.update(pattern=[0, 0, 0])

    body = _embed_state(operator_session)

    assert _a_payouts(body) == [f"{LINE_MULT}.00"]
    assert body["theme"]["paylines"] == [[1, 1, 1]]
    assert body["paytable"]["lines"] == 1


def test_draft_version_shows_live_tables(operator_session):
    SymbolPayout.objects.update(multiplier=Decimal("50"))

    assert _a_payouts(_embed_state(operator_session)) == ["50.00"]


def test_grid_shows_the_frozen_version(operator_session):
    from app_game.models import Game

    do_spin(operator_session, 10, stops(STOP_LINE_WIN))
    Game.objects.filter(pk=operator_session.game_id).update(grid_cols=5)  # edición en vivo

    assert _embed_state(operator_session)["grid"] == {"cols": 3, "rows": 3}


def test_provider_launch_shows_the_frozen_version(operator_session):
    from app_game.models import OperatorGame
    from app_wallet_integration.services import generate_api_key

    op = operator_session.player_session.operator
    OperatorGame.objects.create(operator=op, game=operator_session.game, is_enabled=True)
    do_spin(operator_session, 10, stops(STOP_LINE_WIN))
    SymbolPayout.objects.update(multiplier=Decimal("50"))
    raw_key, _ = generate_api_key(op, label="t")

    resp = APIClient().post(
        "/api/v1/provider/launch/",
        {"game": operator_session.game.slug, "external_player_id": "player-1", "currency": "USD"},
        format="json", HTTP_AUTHORIZATION=f"Api-Key {raw_key}",
    )

    assert resp.status_code == 200, resp.content
    assert _a_payouts(resp.json()) == [f"{LINE_MULT}.00"]
    assert resp.json()["grid"] == {"cols": 3, "rows": 3}


def test_internal_launch_shows_the_frozen_version(internal_session):
    do_spin(internal_session, 10, stops(STOP_LINE_WIN))
    SymbolPayout.objects.update(multiplier=Decimal("50"))
    client = APIClient()
    client.force_authenticate(user=internal_session.player_user)

    resp = client.post("/api/v1/play/launch/", {"game": internal_session.game.slug}, format="json")

    assert resp.status_code == 200, resp.content
    assert _a_payouts(resp.json()) == [f"{LINE_MULT}.00"]
