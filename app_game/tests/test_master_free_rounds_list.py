"""El listado de tiradas gratis del panel master devolvía 500 (serializaba la página
entera con la función de UNA concesión)."""
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from app_game.services import grant_free_rounds

pytestmark = pytest.mark.django_db


def test_master_lists_free_round_grants(operator_session):
    op = operator_session.player_session.operator
    grant_free_rounds(
        operator=op, game=operator_session.game, external_player_id="player-1",
        currency="USD", quantity=3, bet_amount=10,
    )
    master = get_user_model().objects.create_superuser("master@test.local", "master@test.local", "x")
    client = APIClient()
    client.force_authenticate(user=master)

    resp = client.get("/api/v1/master/free-rounds/")

    assert resp.status_code == 200, resp.content[:300]
    body = resp.json()
    assert body["total"] == 1 and len(body["results"]) == 1
    assert body["results"][0]["remaining"] == 3
