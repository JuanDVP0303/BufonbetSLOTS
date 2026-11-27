"""
La inmutabilidad de la auditoría no depende solo del modelo: en PostgreSQL un trigger
rechaza cualquier UPDATE o DELETE sobre la tabla, venga de un QuerySet, del admin o de
SQL directo. (TRUNCATE se cierra con permisos: ver docs/DEPLOYMENT.md.)
"""
import pytest
from django.db import DatabaseError, connection, transaction

from app_audit.models import SpinAuditLog

from .test_audit_chain_concurrency import _record

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.skipif(connection.vendor != "postgresql", reason="Trigger solo en PostgreSQL."),
]


def test_queryset_update_is_rejected_by_the_database():
    rec = _record()

    with pytest.raises(DatabaseError, match="inmutable"), transaction.atomic():
        SpinAuditLog.objects.filter(pk=rec.pk).update(win_amount=999_999)

    rec.refresh_from_db()
    assert rec.win_amount == 0


def test_queryset_delete_is_rejected_by_the_database():
    rec = _record()

    with pytest.raises(DatabaseError, match="inmutable"), transaction.atomic():
        SpinAuditLog.objects.filter(pk=rec.pk).delete()

    assert SpinAuditLog.objects.filter(pk=rec.pk).exists()


def test_raw_sql_update_is_rejected_by_the_database():
    rec = _record()

    with pytest.raises(DatabaseError, match="inmutable"), transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("UPDATE audit_spin_log SET currency = 'EUR' WHERE sequence_number = %s", [rec.pk])


def test_inserts_still_work():
    _record()
    _record()
    assert SpinAuditLog.objects.count() == 2
