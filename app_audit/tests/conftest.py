import pytest

from app_game.tests.conftest import make_internal_session, make_operator_session
from app_game.tests.factories import STOP_LINE_WIN, STOP_NOTHING, STOP_TRIGGER, do_spin, make_fs_game, stops


@pytest.fixture
def fs_game_session_spins(db):
    """Giros reales por los dos servicios: la auditoría que generan debe verificar."""
    game = make_fs_game()
    for gs in (make_operator_session(game), make_internal_session(game)):
        for stop in (STOP_NOTHING, STOP_LINE_WIN, STOP_TRIGGER, STOP_NOTHING):
            do_spin(gs, 10, stops(stop))
