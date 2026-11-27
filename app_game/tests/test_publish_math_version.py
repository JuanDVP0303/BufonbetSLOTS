"""
S14: las ediciones a mano (admin, scripts) sobre una versión ya jugada no se juegan hasta
publicarlas como versión nueva con `publish_math_version`.
"""
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from app_game.models import SymbolPayout
from app_rtp.models import RTPChangeAudit, RTPConfiguration
from app_rtp.services import get_active_rtp_config

from .factories import STOP_LINE_WIN, do_spin, stops

pytestmark = pytest.mark.django_db


def _publish(slug, *args):
    out = StringIO()
    call_command("publish_math_version", slug, *args, stdout=out)
    return out.getvalue()


def test_unpublished_edits_are_reported_and_then_published(operator_session):
    game = operator_session.game
    do_spin(operator_session, 10, stops(STOP_LINE_WIN))  # congela v1
    SymbolPayout.objects.update(multiplier=Decimal("50"))

    with pytest.raises(CommandError, match="sin publicar.*paytable"):
        _publish(game.slug)
    assert get_active_rtp_config(game=game).math_version == "v1"

    out = _publish(game.slug, "--yes", "--reason", "Ajuste de pagos aprobado")

    assert "v2" in out
    cfg = get_active_rtp_config(game=game)
    assert cfg.math_version == "v2"
    assert RTPChangeAudit.objects.get(rtp_configuration=cfg).reason == "Ajuste de pagos aprobado"
    _spin, outcome, _meta = do_spin(operator_session, 10, stops(STOP_LINE_WIN))
    assert outcome.total_win == 10 * 50


def test_nothing_to_publish(operator_session):
    do_spin(operator_session, 10, stops(STOP_LINE_WIN))

    assert "sin cambios" in _publish(operator_session.game.slug, "--yes")
    assert RTPConfiguration.objects.count() == 1


def test_draft_version_needs_no_publish(operator_session):
    SymbolPayout.objects.update(multiplier=Decimal("50"))

    assert "borrador" in _publish(operator_session.game.slug, "--yes")
    assert RTPConfiguration.objects.count() == 1
