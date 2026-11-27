"""
S7: liquidación contra la billetera del operador sin perder dinero ni rastro.

- La intención de débito se registra ANTES de llamar al operador y sobrevive a cualquier
  fallo posterior.
- Si el crédito falla, la tirada es firme y el crédito queda PENDIENTE para reintentarlo
  (no se deshace la tirada: con un timeout, el operador pudo haber pagado ya).
- Un débito ambiguo (timeout, 5xx) o un fallo tras cobrar se reembolsa con un ROLLBACK
  registrado.
"""
import uuid

import pytest
from rest_framework.test import APIClient

from app_game.models import Spin
from app_game.services import execute_spin
from app_wallet_integration.models import TransactionStatus, TransactionType, WalletTransaction
from app_wallet_integration.services import generate_api_key
from app_wallet_integration.wallet import InsufficientWalletFunds, WalletError

from .factories import LINE_MULT, STOP_LINE_WIN, STOP_NOTHING, stops

pytestmark = pytest.mark.django_db


class FakeWallet:
    """Billetera de operador guionizable: registra las llamadas y falla donde se le diga."""

    def __init__(self, fail=None):
        self.fail = dict(fail or {})
        self.calls = []
        self.balance = 100_000

    def _call(self, action, amount, idempotency_key, **_kw):
        self.calls.append((action, idempotency_key))
        exc = self.fail.get(action)
        if exc is not None:
            raise exc
        self.balance += {"debit": -amount, "credit": amount, "rollback": amount}[action]
        return {"balance": self.balance, "external_reference": f"op-{action}-{idempotency_key}"}

    def debit(self, **kw):
        return self._call("debit", **kw)

    def credit(self, **kw):
        return self._call("credit", **kw)

    def rollback(self, **kw):
        return self._call("rollback", **kw)


@pytest.fixture
def wallet(monkeypatch):
    fake = FakeWallet()
    monkeypatch.setattr("app_game.services.get_wallet_client", lambda _op: fake)
    monkeypatch.setattr("app_game.settlement.get_wallet_client", lambda _op: fake, raising=False)
    return fake


def _spin(gs, stop, key=None):
    return execute_spin(
        game_session=gs, bet_amount=10, idempotency_key=key or f"k-{uuid.uuid4()}", rng=stops(stop)
    )


def _txs(tx_type):
    return list(WalletTransaction.objects.filter(type=tx_type).order_by("created_at"))


def test_credit_failure_keeps_the_spin_and_leaves_the_credit_pending(operator_session, wallet):
    wallet.fail["credit"] = WalletError("timeout")

    spin, outcome, meta = _spin(operator_session, STOP_LINE_WIN)

    assert outcome.total_win == 10 * LINE_MULT
    assert Spin.objects.filter(pk=spin.pk).exists()
    assert meta["credit_pending"] is True
    (credit,) = _txs(TransactionType.CREDIT)
    assert credit.status == TransactionStatus.PENDING
    assert credit.spin_id == spin.pk and credit.amount == 10 * LINE_MULT
    assert credit.attempts == 1 and "timeout" in credit.last_error
    (debit,) = _txs(TransactionType.DEBIT)
    assert debit.status == TransactionStatus.CONFIRMED and debit.spin_id == spin.pk
    assert ("rollback", f"{spin.idempotency_key}:rollback") not in wallet.calls  # no se deshace


def test_successful_spin_confirms_debit_and_credit(operator_session, wallet):
    spin, _outcome, meta = _spin(operator_session, STOP_LINE_WIN)

    assert meta["credit_pending"] is False
    assert meta["wallet_balance"] == 100_000 - 10 + 10 * LINE_MULT
    assert [t.status for t in WalletTransaction.objects.filter(spin=spin)] == [TransactionStatus.CONFIRMED] * 2
    assert [a for a, _k in wallet.calls] == ["debit", "credit"]


def test_insufficient_funds_records_the_failed_debit(operator_session, wallet):
    wallet.fail["debit"] = InsufficientWalletFunds("sin saldo")

    with pytest.raises(InsufficientWalletFunds):
        _spin(operator_session, STOP_LINE_WIN)

    (debit,) = _txs(TransactionType.DEBIT)
    assert debit.status == TransactionStatus.FAILED
    assert not _txs(TransactionType.ROLLBACK)  # no se cobró: nada que devolver
    assert not Spin.objects.exists()


def test_ambiguous_debit_failure_is_refunded(operator_session, wallet):
    wallet.fail["debit"] = WalletError("timeout leyendo la respuesta")

    with pytest.raises(WalletError):
        _spin(operator_session, STOP_LINE_WIN, key="amb-1")

    (debit,) = _txs(TransactionType.DEBIT)
    (refund,) = _txs(TransactionType.ROLLBACK)
    assert refund.idempotency_key == "amb-1:rollback" and refund.amount == 10
    assert refund.status == TransactionStatus.CONFIRMED
    assert debit.status == TransactionStatus.ROLLED_BACK
    assert not Spin.objects.exists()


def test_failure_after_charging_refunds_the_debit(operator_session, wallet, monkeypatch):
    def boom(*_a, **_kw):
        raise RuntimeError("fallo interno tras el débito")

    monkeypatch.setattr("app_game.services.free_spins_postupdate", boom)

    with pytest.raises(RuntimeError):
        _spin(operator_session, STOP_LINE_WIN, key="boom-1")

    assert not Spin.objects.exists()
    (debit,) = _txs(TransactionType.DEBIT)
    (refund,) = _txs(TransactionType.ROLLBACK)
    assert debit.status == TransactionStatus.ROLLED_BACK
    assert refund.status == TransactionStatus.CONFIRMED and refund.amount == 10
    assert [a for a, _k in wallet.calls] == ["debit", "rollback"]


def test_retry_of_a_failed_round_needs_a_new_key(operator_session, wallet):
    wallet.fail["debit"] = WalletError("timeout")
    with pytest.raises(WalletError):
        _spin(operator_session, STOP_NOTHING, key="fail-1")
    wallet.fail.clear()

    from django.core.exceptions import ValidationError

    with pytest.raises(ValidationError, match="nueva"):
        _spin(operator_session, STOP_NOTHING, key="fail-1")
    assert not Spin.objects.exists()


def test_s2s_response_flags_a_pending_credit(operator_session, wallet, monkeypatch):
    import types

    wallet.fail["credit"] = WalletError("timeout")
    raw_key, _ = generate_api_key(operator_session.player_session.operator, label="t")
    monkeypatch.setattr(
        "app_game.engine.secrets", types.SimpleNamespace(SystemRandom=lambda: stops(STOP_LINE_WIN))
    )

    resp = APIClient().post(
        "/api/v1/spin/",
        {"game_session": str(operator_session.id), "bet_amount": 10, "idempotency_key": "s2s-1"},
        format="json", HTTP_AUTHORIZATION=f"Api-Key {raw_key}",
    )

    assert resp.status_code == 200, resp.content
    assert resp.json()["credit_pending"] is True
    assert resp.json()["total_win"] == 10 * LINE_MULT


@pytest.mark.skipif(
    __import__("django.db").db.connection.vendor != "postgresql",
    reason="Necesita PostgreSQL (lock de sesión pg_advisory_lock).",
)
@pytest.mark.django_db(transaction=True)
def test_phases_of_concurrent_spins_do_not_interleave(monkeypatch):
    """El HTTP va fuera de las transacciones, pero dos giros de la misma sesión no se
    cruzan: el segundo ve las free spins que disparó el primero y no se cobra."""
    import threading
    import time
    import types

    from django.db import connections

    from .conftest import make_operator_session
    from .factories import STOP_TRIGGER, make_fs_game

    class SlowWallet(FakeWallet):
        def debit(self, **kw):
            time.sleep(0.4)  # ventana entre decidir la tirada y registrarla
            return super().debit(**kw)

    fake = SlowWallet()
    monkeypatch.setattr("app_game.services.get_wallet_client", lambda _op: fake)
    monkeypatch.setattr("app_game.settlement.get_wallet_client", lambda _op: fake)
    monkeypatch.setattr(
        "app_game.engine.secrets", types.SimpleNamespace(SystemRandom=lambda: stops(STOP_TRIGGER))
    )
    gs = make_operator_session(make_fs_game())
    raw_key, _ = generate_api_key(gs.player_session.operator, label="t")
    barrier, results = threading.Barrier(2), []

    def worker(i):
        try:
            barrier.wait()
            resp = APIClient().post(
                "/api/v1/spin/",
                {"game_session": str(gs.id), "bet_amount": 10, "idempotency_key": f"c-{i}"},
                format="json", HTTP_AUTHORIZATION=f"Api-Key {raw_key}",
            )
            results.append((resp.status_code, resp.json().get("in_free_spins")))
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert sorted(results) == [(200, False), (200, True)], results
    assert [a for a, _k in fake.calls] == ["debit"]  # un solo cobro


def test_retry_of_a_spin_with_pending_credit_reports_it(operator_session, wallet):
    wallet.fail["credit"] = WalletError("timeout")
    spin, _outcome, _meta = _spin(operator_session, STOP_LINE_WIN, key="pend-1")

    again, _o, meta = _spin(operator_session, STOP_NOTHING, key="pend-1")

    assert again.pk == spin.pk
    assert meta["replayed"] is True and meta["credit_pending"] is True
