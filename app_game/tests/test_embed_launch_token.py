"""S9: el token del iframe viajaba en la URL (?t=) y servía para jugar durante 8 h: quedaba
en el historial, en los logs de los proxies y en el src del iframe del operador.

Ahora el token de la URL es de LANZAMIENTO: dura poco (EMBED_LAUNCH_TOKEN_TTL) y se canjea
UNA vez en POST /embed/session/ por el token de JUEGO, que el iframe guarda en memoria.
Con el de lanzamiento no se puede jugar, y uno ya canjeado no vuelve a servir.
"""
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from app_game.models import OperatorGame
from app_wallet_integration.services import generate_api_key
from app_wallet_integration.tokens import make_launch_token

from .conftest import make_operator_session

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clean_cache():
    cache.clear()


def _bearer(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def _launch(fs_game):
    gs = make_operator_session(fs_game)
    op = gs.player_session.operator
    OperatorGame.objects.create(operator=op, game=fs_game, is_enabled=True)
    raw_key, _ = generate_api_key(op, label="test")
    resp = APIClient().post(
        "/api/v1/provider/launch/",
        {"game": fs_game.slug, "external_player_id": "player-1", "currency": "USD"},
        format="json", HTTP_AUTHORIZATION=f"Api-Key {raw_key}",
    )
    assert resp.status_code == 200, resp.content
    return resp.json()


def _exchange(launch_token):
    return APIClient().post("/api/v1/embed/session/", {}, format="json", **_bearer(launch_token))


def test_launch_token_in_url_cannot_play(fs_game):
    body = _launch(fs_game)
    url_token = parse_qs(urlsplit(body["embed_url"]).query)["t"][0]
    assert url_token == body["session_token"]
    assert body["expires_in"] <= 600
    resp = APIClient().get("/api/v1/embed/state/", **_bearer(url_token))
    assert resp.status_code in (401, 403)


def test_exchange_gives_a_play_token_once(fs_game):
    url_token = _launch(fs_game)["session_token"]

    first = _exchange(url_token)
    assert first.status_code == 200, first.content
    play = first.json()["session_token"]
    assert APIClient().get("/api/v1/embed/state/", **_bearer(play)).status_code == 200

    # Reutilizar el de la URL (historial, logs, otra pestaña): rechazado.
    assert _exchange(url_token).status_code in (401, 403)


def test_play_token_cannot_be_exchanged(fs_game):
    url_token = _launch(fs_game)["session_token"]
    play = _exchange(url_token).json()["session_token"]
    assert _exchange(play).status_code in (401, 403)


def test_expired_launch_token_is_rejected(fs_game):
    gs = make_operator_session(fs_game)
    token = make_launch_token(gs, now=timezone.now() - timedelta(minutes=30))
    assert _exchange(token).status_code in (401, 403)


def test_untyped_legacy_token_cannot_play(fs_game):
    gs = make_operator_session(fs_game)
    now = timezone.now()
    legacy = jwt.encode(
        {"gs": str(gs.id), "iat": int(now.timestamp()), "exp": int((now + timedelta(hours=8)).timestamp())},
        settings.SECRET_KEY, algorithm="HS256",
    )
    assert APIClient().get("/api/v1/embed/state/", **_bearer(legacy)).status_code in (401, 403)
