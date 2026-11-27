"""
S7: el cron process_wallet_outbox reintenta créditos y reembolsos pendientes y reembolsa
los débitos huérfanos (de una petición que murió entre cobrar y registrar la tirada).
"""
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from app_wallet_integration.models import TransactionStatus, TransactionType, WalletTransaction
from app_wallet_integration.wallet import WalletError

from .factories import LINE_MULT, STOP_LINE_WIN, stops
from .test_wallet_settlement import FakeWallet, _spin

pytestmark = pytest.mark.django_db


@pytest.fixture
def wallet(monkeypatch):
    fake = FakeWallet()
    monkeypatch.setattr("app_game.services.get_wallet_client", lambda _op: fake)
    monkeypatch.setattr("app_game.settlement.get_wallet_client", lambda _op: fake)
    return fake


def _age(minutes=5):
    WalletTransaction.objects.update(updated_at=timezone.now() - timedelta(minutes=minutes))


def _run():
    out = StringIO()
    call_command("process_wallet_outbox", stdout=out)
    return out.getvalue()


def test_pending_credit_is_delivered_by_the_cron(operator_session, wallet):
    wallet.fail["credit"] = WalletError("timeout")
    spin, _outcome, _meta = _spin(operator_session, STOP_LINE_WIN, key="cr-1")
    wallet.fail.clear()
    _age()

    out = _run()

    credit = WalletTransaction.objects.get(type=TransactionType.CREDIT)
    assert credit.status == TransactionStatus.CONFIRMED and credit.attempts == 2
    assert ("credit", "cr-1:credit") in wallet.calls  # misma clave en el reintento
    assert wallet.calls.count(("credit", "cr-1:credit")) == 2
    assert "1 entregados" in out


def test_credit_still_failing_stays_pending_and_counts_attempts(operator_session, wallet):
    wallet.fail["credit"] = WalletError("timeout")
    _spin(operator_session, STOP_LINE_WIN)
    _age()

    _run()

    credit = WalletTransaction.objects.get(type=TransactionType.CREDIT)
    assert credit.status == TransactionStatus.PENDING and credit.attempts == 2


def test_orphan_confirmed_debit_is_refunded(operator_session, wallet):
    ps = operator_session.player_session
    WalletTransaction.objects.create(
        operator=ps.operator, player_session=ps, type=TransactionType.DEBIT, amount=10,
        currency="USD", idempotency_key="orphan-1:debit", status=TransactionStatus.CONFIRMED,
    )
    _age()

    _run()

    debit = WalletTransaction.objects.get(idempotency_key="orphan-1:debit")
    refund = WalletTransaction.objects.get(idempotency_key="orphan-1:rollback")
    assert refund.status == TransactionStatus.CONFIRMED and refund.amount == 10
    assert debit.status == TransactionStatus.ROLLED_BACK
    assert wallet.calls == [("rollback", "orphan-1:rollback")]


def test_unresolved_pending_debit_is_refunded(operator_session, wallet):
    ps = operator_session.player_session
    WalletTransaction.objects.create(
        operator=ps.operator, player_session=ps, type=TransactionType.DEBIT, amount=10,
        currency="USD", idempotency_key="stuck-1:debit", status=TransactionStatus.PENDING,
    )
    _age()

    _run()

    assert WalletTransaction.objects.get(idempotency_key="stuck-1:debit").status == TransactionStatus.ROLLED_BACK


def test_recent_and_settled_transactions_are_left_alone(operator_session, wallet):
    spin, _outcome, _meta = _spin(operator_session, STOP_LINE_WIN)  # todo confirmado
    _age()
    wallet.calls.clear()

    _run()
    _run()  # idempotente

    assert wallet.calls == []
    assert WalletTransaction.objects.filter(spin=spin, status=TransactionStatus.CONFIRMED).count() == 2


def test_insufficient_funds_debit_is_never_refunded(operator_session, wallet):
    from app_wallet_integration.wallet import InsufficientWalletFunds

    wallet.fail["debit"] = InsufficientWalletFunds("sin saldo")
    with pytest.raises(InsufficientWalletFunds):
        _spin(operator_session, STOP_LINE_WIN)
    _age()
    wallet.calls.clear()

    _run()

    assert wallet.calls == []
    assert not WalletTransaction.objects.filter(type=TransactionType.ROLLBACK).exists()


def test_failed_refund_is_retried(operator_session, wallet):
    wallet.fail["debit"] = WalletError("timeout")
    wallet.fail["rollback"] = WalletError("caído")
    with pytest.raises(WalletError):
        _spin(operator_session, STOP_LINE_WIN, key="rb-1")
    wallet.fail.clear()
    _age()

    _run()

    assert WalletTransaction.objects.get(idempotency_key="rb-1:rollback").status == TransactionStatus.CONFIRMED
    assert WalletTransaction.objects.get(idempotency_key="rb-1:debit").status == TransactionStatus.ROLLED_BACK


def test_credit_amount_matches_the_win(operator_session, wallet):
    wallet.fail["credit"] = WalletError("timeout")
    _spin(operator_session, STOP_LINE_WIN)
    wallet.fail.clear()
    _age()
    before = wallet.balance

    _run()

    assert wallet.balance == before + 10 * LINE_MULT
