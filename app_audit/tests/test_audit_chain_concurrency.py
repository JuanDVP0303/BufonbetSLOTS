"""
S8: la cadena de hashes de la auditoría no puede bifurcarse con giros simultáneos.
"""
import threading
import time
import uuid
from decimal import Decimal

import pytest
from django.db import connection, connections

from app_audit.models import SpinAuditLog

needs_pg = pytest.mark.skipif(
    connection.vendor != "postgresql",
    reason="Necesita PostgreSQL (SLOT_TEST_PG_HOST): la serialización usa pg_advisory_xact_lock.",
)


def _record(**over):
    data = dict(
        spin_id=uuid.uuid4(), operator_id=None, player_user_id=1, external_player_id="p1",
        game_id=uuid.uuid4(), bet_amount=10, win_amount=0, currency="USD",
        matrix_result=[["A", "B", "C"]], winning_lines=[], rtp_applied=Decimal("0.9600"),
        rtp_config_id=uuid.uuid4(), math_version="v1", rng_algorithm="secrets.SystemRandom",
        rng_seed="[0, 1, 2]",
    )
    data.update(over)
    return SpinAuditLog.objects.create(**data)


@needs_pg
@pytest.mark.django_db(transaction=True)
def test_concurrent_audit_writes_do_not_fork_the_chain(monkeypatch):
    original = SpinAuditLog.compute_record_hash

    def slow_hash(self):
        time.sleep(0.4)  # ventana entre leer el último registro e insertar el nuevo
        return original(self)

    monkeypatch.setattr(SpinAuditLog, "compute_record_hash", slow_hash)
    barrier = threading.Barrier(2)
    errors = []

    def worker():
        try:
            barrier.wait()
            _record()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert not errors, errors
    first, second = SpinAuditLog.objects.order_by("sequence_number")
    assert first.prev_hash == ""
    assert second.prev_hash == first.record_hash  # no dos registros con el mismo prev_hash
