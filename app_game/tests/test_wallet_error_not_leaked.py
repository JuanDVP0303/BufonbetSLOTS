"""Un fallo de la billetera del operador no debe devolver al cliente lo que respondió
esa billetera.

Antes, `/embed/spin/` (el jugador) y `/spin/` (el operador) contestaban
"Billetera del operador: <mensaje>", y el mensaje lleva el cuerpo de la respuesta HTTP de
la billetera. Como la URL de la billetera la configura el operador, eso servía para leer
respuestas de servicios internos del servidor (SSRF con lectura). El detalle queda en el
log del servidor.
"""
import logging
import uuid

import pytest
from rest_framework.test import APIClient

from app_wallet_integration.models import WalletMode
from app_wallet_integration.services import generate_api_key
from app_wallet_integration.tokens import make_session_token
from app_wallet_integration.wallet import WalletError

from .conftest import make_operator_session

pytestmark = pytest.mark.django_db

INTERNAL = "SECRETO-INTERNO root:x:0:0"


class _LeakyWallet:
    def debit(self, **_kw):
        raise WalletError(f"Billetera del operador respondió 500: {INTERNAL}")

    credit = rollback = debit


@pytest.fixture
def seamless_session(fs_game, monkeypatch):
    gs = make_operator_session(fs_game)
    op = gs.player_session.operator
    op.wallet_mode = WalletMode.SEAMLESS
    op.save(update_fields=["wallet_mode"])
    monkeypatch.setattr("app_game.services.get_wallet_client", lambda _op: _LeakyWallet())
    return gs


def _assert_generic_502(resp, caplog):
    assert resp.status_code == 502, resp.content
    assert INTERNAL not in resp.content.decode()
    assert resp.json()["code"] == "wallet_error"
    # El detalle no se pierde: queda en el log del servidor.
    assert any(INTERNAL in r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING)


def test_embed_spin_hides_wallet_response(seamless_session, caplog):
    gs = seamless_session
    resp = APIClient().post(
        "/api/v1/embed/spin/",
        {"bet_amount": 10, "idempotency_key": f"t-{uuid.uuid4()}"},
        format="json",
        HTTP_AUTHORIZATION=f"Bearer {make_session_token(gs)}",
    )
    _assert_generic_502(resp, caplog)


def test_s2s_spin_hides_wallet_response(seamless_session, caplog):
    gs = seamless_session
    raw_key, _ = generate_api_key(gs.player_session.operator, label="test")
    resp = APIClient().post(
        "/api/v1/spin/",
        {"game_session": str(gs.id), "bet_amount": 10, "idempotency_key": f"t-{uuid.uuid4()}"},
        format="json",
        HTTP_AUTHORIZATION=f"Api-Key {raw_key}",
    )
    _assert_generic_502(resp, caplog)
