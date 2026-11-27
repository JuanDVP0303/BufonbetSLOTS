"""
El giro servidor a servidor (/api/v1/spin/) debe responder con un código claro cuando la
billetera del operador rechaza o falla, como ya hace el iframe: 402 si no hay saldo y 502
si la billetera no responde. Antes estas excepciones salían como un 500 genérico.
"""
import uuid

import pytest
from rest_framework.test import APIClient

from app_game.models import Spin
from app_wallet_integration.services import generate_api_key
from app_wallet_integration.wallet import InsufficientWalletFunds, WalletError

from .conftest import make_operator_session

pytestmark = pytest.mark.django_db


class _FailingWallet:
    def __init__(self, exc):
        self.exc = exc

    def debit(self, **_kw):
        raise self.exc

    credit = rollback = debit


def _s2s_spin(gs):
    raw_key, _ = generate_api_key(gs.player_session.operator, label="test")
    return APIClient().post(
        "/api/v1/spin/",
        {"game_session": str(gs.id), "bet_amount": 10, "idempotency_key": f"t-{uuid.uuid4()}"},
        format="json", HTTP_AUTHORIZATION=f"Api-Key {raw_key}",
    )


@pytest.mark.parametrize(
    "exc, expected",
    [
        (InsufficientWalletFunds("sin saldo"), 402),
        (WalletError("timeout"), 502),
    ],
)
def test_s2s_spin_maps_wallet_errors(fs_game, monkeypatch, exc, expected):
    gs = make_operator_session(fs_game)
    monkeypatch.setattr("app_game.services.get_wallet_client", lambda _op: _FailingWallet(exc))

    resp = _s2s_spin(gs)

    assert resp.status_code == expected, resp.content
    if expected == 402:
        assert resp.json()["code"] == "insufficient_funds"
    # Un débito rechazado no deja ningún giro registrado.
    assert not Spin.objects.filter(game_session=gs).exists()
