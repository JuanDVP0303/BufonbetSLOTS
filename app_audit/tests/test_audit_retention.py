"""
La auditoría de giros se conserva siempre (en Colombia y México se exige guardar el
historial de jugadas durante años). Ningún comando de mantenimiento la borra: un casino
con giros se desactiva en lugar de borrarse.
"""
import pytest
from django.core.management import CommandError, call_command

from app_audit.models import SpinAuditLog
from app_game.models import Game, Spin

pytestmark = pytest.mark.django_db


def test_delete_game_with_spins_deactivates_instead_of_deleting(fs_game_session_spins):
    game = Game.objects.get()
    audit_before = SpinAuditLog.objects.filter(game_id=game.id).count()
    assert audit_before > 0

    call_command("delete_game", game.slug)

    game.refresh_from_db()
    assert game.is_active is False
    assert Spin.objects.filter(game=game).count() == audit_before
    assert SpinAuditLog.objects.filter(game_id=game.id).count() == audit_before


def test_delete_game_force_no_longer_deletes_the_audit(fs_game_session_spins):
    # El antiguo --force ya no existe (argparse lo toma como --force-color): no borra nada.
    audit_before = SpinAuditLog.objects.count()

    call_command("delete_game", Game.objects.get().slug, "--force")

    assert Game.objects.filter(is_active=False).count() == 1
    assert SpinAuditLog.objects.count() == audit_before


def test_delete_game_without_spins_still_deletes():
    from app_game.tests.factories import make_fs_game

    game = make_fs_game()

    call_command("delete_game", game.slug)

    assert not Game.objects.filter(pk=game.pk).exists()


def test_reset_test_data_cannot_wipe_the_audit(fs_game_session_spins):
    audit_before = SpinAuditLog.objects.count()

    with pytest.raises(CommandError):
        call_command("reset_test_data", "--yes", "--wipe-audit")
    call_command("reset_test_data", "--yes")

    assert SpinAuditLog.objects.count() == audit_before
