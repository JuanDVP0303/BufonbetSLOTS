import pytest
from django.contrib.auth import get_user_model

from app_accounts.models import PlayerWallet
from app_game.models import GameSession
from app_wallet_integration.models import Operator, PlayerSession, WalletMode

from .factories import make_fs_game

START_BALANCE = 1_000_000


@pytest.fixture
def fs_game(db):
    return make_fs_game()


def make_operator_session(game):
    op = Operator.objects.create(name="Op Test", code=f"op-{game.slug}", wallet_mode=WalletMode.DEMO)
    ps = PlayerSession.objects.create(
        operator=op, external_player_id="player-1", currency="USD", demo_balance=START_BALANCE
    )
    return GameSession.objects.create(game=game, player_session=ps, currency="USD", is_open=True)


def make_internal_session(game):
    user = get_user_model().objects.create_user(
        username=f"player-{game.slug}@test.local", email=f"player-{game.slug}@test.local", password="x"
    )
    PlayerWallet.objects.create(user=user, balance=START_BALANCE, currency="USD")
    return GameSession.objects.create(game=game, player_user=user, currency="USD", is_open=True)


@pytest.fixture
def operator_session(fs_game):
    return make_operator_session(fs_game)


@pytest.fixture
def internal_session(fs_game):
    return make_internal_session(fs_game)


@pytest.fixture(params=["operator", "internal"])
def any_session(request):
    """La misma prueba sobre los dos servicios de giro (operador y jugador interno)."""
    return request.getfixturevalue(f"{request.param}_session")
