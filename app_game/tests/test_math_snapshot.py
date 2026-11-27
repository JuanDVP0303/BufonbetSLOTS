"""
S14: cada versión de la matemática se congela (foto inmutable con hash) en su primera
tirada, y los giros se juegan SIEMPRE desde esa foto. Editar después las tablas en vivo
(admin, scripts) no cambia lo que se juega ni lo que se auditó con esa versión.
"""
from decimal import Decimal

import pytest
from django.db import DatabaseError, connection, transaction

from app_game.models import MathModelSnapshot, MathSnapshotImmutableError, SymbolPayout
from app_game.mathspec import live_spec, spec_sha256

from .factories import LINE_MULT, STOP_LINE_WIN, do_spin, stops

pytestmark = pytest.mark.django_db


def test_first_spin_freezes_the_live_math(any_session):
    game = any_session.game
    expected = live_spec(game, "v1")

    spin, _outcome, _meta = do_spin(any_session, 10, stops(STOP_LINE_WIN))

    snap = MathModelSnapshot.objects.get(game=game, math_version=spin.math_version)
    assert snap.spec == expected
    assert snap.sha256 == spec_sha256(expected)


def test_live_edits_do_not_change_a_played_version(any_session):
    do_spin(any_session, 10, stops(STOP_LINE_WIN))  # congela v1
    # Edición directa de la paytable (admin / script), sin publicar versión nueva.
    SymbolPayout.objects.filter(game=any_session.game).update(multiplier=Decimal("50"))

    spin, outcome, _meta = do_spin(any_session, 10, stops(STOP_LINE_WIN))

    assert outcome.total_win == 10 * LINE_MULT
    assert spin.math_version == "v1"


def test_unplayed_version_is_still_a_draft(any_session):
    # Sin tiradas todavía: los cambios en vivo sí cuentan (se congelan en la 1.ª tirada).
    SymbolPayout.objects.filter(game=any_session.game).update(multiplier=Decimal("50"))

    _spin, outcome, _meta = do_spin(any_session, 10, stops(STOP_LINE_WIN))

    assert outcome.total_win == 10 * 50


def test_snapshot_is_immutable(any_session):
    do_spin(any_session, 10, stops(STOP_LINE_WIN))
    snap = MathModelSnapshot.objects.get()

    snap.spec = {"tampered": True}
    with pytest.raises(MathSnapshotImmutableError):
        snap.save()
    with pytest.raises(MathSnapshotImmutableError):
        snap.delete()


@pytest.mark.skipif(connection.vendor != "postgresql", reason="Trigger solo en PostgreSQL.")
def test_snapshot_table_rejects_direct_updates(any_session):
    do_spin(any_session, 10, stops(STOP_LINE_WIN))

    with pytest.raises(DatabaseError, match="inmutable"), transaction.atomic():
        MathModelSnapshot.objects.update(sha256="0" * 64)
