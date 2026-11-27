"""
S14: cualquier tirada se reproduce con la foto de SU versión y sus paradas registradas,
aunque después se haya recalibrado o redimensionado el casino.
"""
import json
from decimal import Decimal

import pytest
from django.core.management import CommandError, call_command

from app_game.mathspec import replay_spin
from app_game.models import Spin, SymbolPayout
from app_game.services import set_game_target_rtp

from .factories import STOP_LINE_WIN, STOP_NOTHING, STOP_TRIGGER, do_spin, stops
from .test_math_versioning import _fast_calibration  # noqa: F401  (fixture autouse)

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("stop", [STOP_LINE_WIN, STOP_NOTHING, STOP_TRIGGER])
def test_spin_replays_with_its_version(any_session, stop):
    spin, _outcome, _meta = do_spin(any_session, 10, stops(stop))

    result = replay_spin(spin)

    assert result.ok, result.differences
    assert result.math_version == "v1" and len(result.sha256) == 64


def test_old_spin_still_replays_after_recalibration(operator_session):
    spin, _outcome, _meta = do_spin(operator_session, 10, stops(STOP_LINE_WIN))
    set_game_target_rtp(operator_session.game, Decimal("0.90"))  # v2, paytable distinta
    SymbolPayout.objects.update(multiplier=Decimal("77"))  # y además edición en vivo

    assert replay_spin(spin).ok


def test_replay_detects_a_spin_that_does_not_match_its_math(operator_session):
    spin, _outcome, _meta = do_spin(operator_session, 10, stops(STOP_LINE_WIN))
    Spin.objects.filter(pk=spin.pk).update(rng_seed=json.dumps([STOP_NOTHING] * 3))
    spin.refresh_from_db()

    result = replay_spin(spin)

    assert not result.ok
    assert any("matriz" in d for d in result.differences)


def test_replay_command(operator_session):
    spin, _outcome, _meta = do_spin(operator_session, 10, stops(STOP_LINE_WIN))
    call_command("replay_spin", str(spin.pk))

    Spin.objects.filter(pk=spin.pk).update(rng_seed=json.dumps([STOP_NOTHING] * 3))
    with pytest.raises(CommandError, match="no coincide"):
        call_command("replay_spin", str(spin.pk))
