"""
S8: la cadena de auditoría se verifica de punta a punta: detecta contenido alterado y
registros borrados en medio de la cadena.
"""
from contextlib import contextmanager

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from app_audit.chain import verify_audit_chain
from app_audit.models import SpinAuditLog

from .test_audit_chain_concurrency import _record


@contextmanager
def tampering():
    """Simula a alguien con privilegios de dueño de la tabla que desactiva el trigger de
    inmutabilidad (PostgreSQL) para alterar la auditoría: la verificación debe cazarlo."""
    if connection.vendor != "postgresql":
        yield
        return
    with connection.cursor() as cur:
        cur.execute("ALTER TABLE audit_spin_log DISABLE TRIGGER audit_spin_log_immutable")
    try:
        yield
    finally:
        with connection.cursor() as cur:
            cur.execute("ALTER TABLE audit_spin_log ENABLE TRIGGER audit_spin_log_immutable")


@pytest.mark.django_db
def test_verify_accepts_an_intact_chain():
    for _ in range(3):
        _record()

    report = verify_audit_chain()

    assert report.ok
    assert report.checked == 3
    assert report.head_hash == SpinAuditLog.objects.order_by("-sequence_number").first().record_hash


@pytest.mark.django_db
def test_verify_detects_altered_content():
    _a, b, _c = (_record() for _ in range(3))
    with tampering():
        SpinAuditLog.objects.filter(pk=b.pk).update(win_amount=999_999)  # salta save()

    report = verify_audit_chain()

    assert not report.ok
    assert [(p.sequence_number, p.kind) for p in report.problems] == [(b.pk, "content")]


@pytest.mark.django_db
def test_verify_detects_a_deleted_record_in_the_middle():
    _a, b, c = (_record() for _ in range(3))
    with tampering():
        SpinAuditLog.objects.filter(pk=b.pk).delete()  # QuerySet.delete salta el modelo

    report = verify_audit_chain()

    assert [(p.sequence_number, p.kind) for p in report.problems] == [(c.pk, "link")]


@pytest.mark.django_db
def test_verify_command_fails_on_a_broken_chain():
    a = _record()
    _record()
    with tampering():
        SpinAuditLog.objects.filter(pk=a.pk).update(currency="EUR")

    with pytest.raises(CommandError, match="Cadena de auditoría rota"):
        call_command("verify_audit_chain")


@pytest.mark.django_db
def test_verify_on_real_spins(fs_game_session_spins):
    assert verify_audit_chain().ok
