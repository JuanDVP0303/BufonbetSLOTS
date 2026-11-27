"""
S14: cambiar la matemática de una versión YA JUGADA (RTP objetivo, tamaño de rejilla)
abre una versión nueva con su propia RTPConfiguration y cierra la anterior; las tiradas
antiguas conservan su versión. Una versión sin jugar se edita en el sitio.
"""
from decimal import Decimal

import pytest

from app_game.models import MathModelSnapshot, ReelStrip
from app_game.services import resize_game, set_game_target_rtp
from app_rtp.models import RTPChangeAudit, RTPConfiguration
from app_rtp.services import get_active_rtp_config

from .factories import STOP_LINE_WIN, do_spin, stops

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fast_calibration(monkeypatch):
    """La precisión del cuadre no importa aquí: simulaciones cortas para que vaya rápido."""
    import app_game.services as services

    original = services._simulated_rtp
    monkeypatch.setattr(
        services, "_simulated_rtp",
        lambda game, math_version, bet, spins, seeds=3: original(game, math_version, bet, 2_000, seeds=1),
    )


def test_recalibrating_a_played_version_opens_a_new_one(operator_session):
    game = operator_session.game
    spin, _outcome, _meta = do_spin(operator_session, 10, stops(STOP_LINE_WIN))
    old_cfg = spin.rtp_config
    old_snapshot = MathModelSnapshot.objects.get(game=game, math_version="v1")

    set_game_target_rtp(game, Decimal("0.90"))

    new_cfg = get_active_rtp_config(game=game)
    assert new_cfg.pk != old_cfg.pk
    assert new_cfg.math_version == "v2"
    assert new_cfg.target_rtp == Decimal("0.9000")
    assert new_cfg.certification_reference == ""  # versión nueva: sin certificar
    old_cfg.refresh_from_db()
    assert old_cfg.is_active is False and old_cfg.effective_to is not None
    assert old_cfg.target_rtp == Decimal("0.9500")  # la configuración jugada no se toca
    assert ReelStrip.objects.filter(game=game, math_version="v2").count() == 3
    assert RTPChangeAudit.objects.filter(rtp_configuration=new_cfg).count() == 1
    # La foto de v1 sigue intacta y la siguiente tirada juega v2.
    assert MathModelSnapshot.objects.get(pk=old_snapshot.pk).sha256 == old_snapshot.sha256
    spin2, _o, _m = do_spin(operator_session, 10, stops(STOP_LINE_WIN))
    assert spin2.math_version == "v2" and spin2.rtp_config_id == new_cfg.pk


def test_recalibrating_an_unplayed_version_edits_it_in_place(operator_session):
    game = operator_session.game
    cfg = get_active_rtp_config(game=game)

    set_game_target_rtp(game, Decimal("0.90"))

    assert get_active_rtp_config(game=game).pk == cfg.pk
    assert RTPConfiguration.objects.filter(game=game).count() == 1
    assert not MathModelSnapshot.objects.exists()


def test_resizing_a_played_version_keeps_the_old_grid_for_old_spins(operator_session):
    game = operator_session.game
    spin, _outcome, _meta = do_spin(operator_session, 10, stops(STOP_LINE_WIN))

    resize_game(game, grid_cols=4, grid_rows=3)

    assert MathModelSnapshot.objects.get(game=game, math_version="v1").spec["grid"] == {"cols": 3, "rows": 3}
    assert ReelStrip.objects.filter(game=game, math_version="v1").count() == 3  # no se borran
    new_cfg = get_active_rtp_config(game=game)
    assert new_cfg.math_version == "v2"
    spin2, outcome2, _m = do_spin(operator_session, 10, stops(0, cols=4))
    assert spin2.math_version == "v2"
    assert len(outcome2.matrix[0]) == 4
