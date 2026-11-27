"""
Liquidación contra la billetera del operador (S7): patrón outbox, sin HTTP dentro de las
transacciones de la BD y sin perder el rastro de ningún movimiento de dinero.

Reglas:
  - Toda llamada a la billetera tiene antes su WalletTransaction PENDING CONFIRMADA en la
    BD, así que sobrevive a cualquier fallo o caída posterior.
  - Las transiciones de estado son condicionales (UPDATE ... WHERE status = ...): si la
    petición y el cron compiten por la misma transacción, gana uno y el otro lo ve.
  - DEBIT: PENDING → CONFIRMED | FAILED. Un débito FAILED por fallo ambiguo (timeout,
    5xx), o uno CONFIRMED que no llegó a tener tirada, se ANULA y se reembolsa con un
    ROLLBACK; cuando el reembolso se confirma, el débito pasa a ROLLED_BACK.
  - CREDIT y ROLLBACK son obligaciones: se reintentan hasta CONFIRMED (cron
    process_wallet_outbox), siempre con la misma idempotency_key.
"""
import hashlib
import logging
from contextlib import contextmanager
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from app_wallet_integration.models import TransactionStatus, TransactionType, WalletTransaction
from app_wallet_integration.wallet import InsufficientWalletFunds, WalletError, get_wallet_client

logger = logging.getLogger(__name__)

# Un débito sin resolver o sin tirada más allá de esto es de una petición muerta (el
# timeout HTTP es de 10 s): el cron lo trata como ambiguo y lo reembolsa.
ORPHAN_AFTER = timedelta(minutes=2)
# Margen antes de que el cron reintente un crédito o reembolso pendiente (la petición que
# lo creó suele entregarlo enseguida).
RETRY_AFTER = timedelta(seconds=30)
ALERT_AFTER_ATTEMPTS = 10


@contextmanager
def session_spin_lock(game_session_id):
    """
    Serializa los giros de una sesión a lo largo de VARIAS transacciones (débito → tirada
    → crédito): el HTTP va fuera de las transacciones y aun así dos giros de la misma
    sesión no se cruzan. Lock de sesión de PostgreSQL (reentrante); en otros motores no
    hace nada (los tests sin PG no son concurrentes).
    """
    if connection.vendor != "postgresql":
        yield
        return
    key = int.from_bytes(
        hashlib.sha256(f"slotforge:spin:{game_session_id}".encode()).digest()[:8], "big", signed=True
    )
    with connection.cursor() as cur:
        cur.execute("SELECT pg_advisory_lock(%s)", [key])
    try:
        yield
    finally:
        try:
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", [key])
        except Exception:  # noqa: BLE001
            # Transacción abortada: cerrar la conexión libera el lock de sesión.
            logger.exception("No se pudo liberar el lock de la sesión %s; se cierra la conexión.", game_session_id)
            connection.close()


def record(*, operator, player_session, tx_type, amount, idempotency_key, spin=None):
    """Registra (idempotente) la intención de un movimiento. Devuelve (tx, creada)."""
    return WalletTransaction.objects.get_or_create(
        operator=operator,
        idempotency_key=idempotency_key,
        defaults=dict(
            player_session=player_session, spin=spin, type=tx_type, amount=amount,
            currency=player_session.currency, status=TransactionStatus.PENDING,
        ),
    )


def transition(tx, from_status, to_status, **fields):
    """Cambio de estado condicional. True si esta llamada lo hizo (y refresca `tx`)."""
    done = WalletTransaction.objects.filter(pk=tx.pk, status=from_status).update(
        status=to_status, updated_at=timezone.now(), **fields
    )
    tx.refresh_from_db()
    return bool(done)


def _reference(tx):
    if tx.type == TransactionType.CREDIT:
        return str(tx.spin_id or "")
    if tx.type == TransactionType.ROLLBACK:
        return tx.idempotency_key.rsplit(":", 1)[0]
    return ""


def deliver(tx, wallet=None):
    """
    Entrega un movimiento PENDING a la billetera, fuera de cualquier transacción.
    CONFIRMED si responde bien. Si falla, queda PENDING con el intento anotado; un DEBIT
    rechazado por saldo pasa a FAILED. Para DEBIT, el error se propaga (decide quien
    llama); para CREDIT y ROLLBACK no: quedan para el cron.
    """
    if tx.status != TransactionStatus.PENDING:
        return tx
    wallet = wallet or get_wallet_client(tx.operator)
    method = {
        TransactionType.DEBIT: wallet.debit,
        TransactionType.CREDIT: wallet.credit,
        TransactionType.ROLLBACK: wallet.rollback,
    }[tx.type]
    try:
        resp = method(
            external_player_id=tx.player_session.external_player_id, amount=tx.amount,
            currency=tx.currency, idempotency_key=tx.idempotency_key, reference=_reference(tx),
        )
    except WalletError as exc:
        error = f"{type(exc).__name__}: {exc}"[:2000]
        if tx.type == TransactionType.DEBIT and isinstance(exc, InsufficientWalletFunds):
            transition(tx, TransactionStatus.PENDING, TransactionStatus.FAILED,
                       attempts=F("attempts") + 1, last_error=error)
        else:
            WalletTransaction.objects.filter(pk=tx.pk, status=TransactionStatus.PENDING).update(
                attempts=F("attempts") + 1, last_error=error, updated_at=timezone.now()
            )
            tx.refresh_from_db()
            if tx.type != TransactionType.DEBIT and tx.attempts >= ALERT_AFTER_ATTEMPTS:
                logger.error("%s %s sin entregar tras %s intentos: %s",
                             tx.type, tx.idempotency_key, tx.attempts, error)
        if tx.type == TransactionType.DEBIT:
            raise
        return tx
    transition(
        tx, TransactionStatus.PENDING, TransactionStatus.CONFIRMED,
        attempts=F("attempts") + 1, last_error="",
        external_reference=str(resp.get("external_reference", ""))[:140], response_payload=resp,
    )
    if tx.type == TransactionType.ROLLBACK and tx.status == TransactionStatus.CONFIRMED:
        _mark_debit_refunded(tx)
    return tx


def _mark_debit_refunded(rollback_tx):
    base = rollback_tx.idempotency_key.rsplit(":", 1)[0]
    WalletTransaction.objects.filter(
        operator_id=rollback_tx.operator_id, idempotency_key=f"{base}:debit",
        status=TransactionStatus.FAILED,
    ).update(status=TransactionStatus.ROLLED_BACK, updated_at=timezone.now())


def void_and_refund(debit, reason, wallet=None):
    """
    Anula un débito (CONFIRMED o PENDING → FAILED) y registra y entrega su reembolso. Si
    otro proceso ya lo anuló o lo usó en una tirada, no hace nada. Devuelve el ROLLBACK
    (o None si no tocaba).
    """
    voided = False
    for current in (TransactionStatus.CONFIRMED, TransactionStatus.PENDING):
        filters = {"pk": debit.pk, "status": current, "spin__isnull": True}
        if WalletTransaction.objects.filter(**filters).update(
            status=TransactionStatus.FAILED, last_error=reason[:2000], updated_at=timezone.now()
        ):
            voided = True
            break
    debit.refresh_from_db()
    if not voided:
        return None  # ya lo anuló otro (petición o cron), que se ocupa del reembolso
    return refund(debit, wallet=wallet)


def refund(debit, wallet=None):
    """Registra (idempotente) y entrega el ROLLBACK de un débito ya anulado (FAILED)."""
    base = debit.idempotency_key.rsplit(":", 1)[0]
    with transaction.atomic():
        rollback_tx, _ = record(
            operator=debit.operator, player_session=debit.player_session,
            tx_type=TransactionType.ROLLBACK, amount=debit.amount,
            idempotency_key=f"{base}:rollback",
        )
    return deliver(rollback_tx, wallet=wallet)


def process_outbox(*, now=None):
    """
    Trabajo periódico (cron, ver comando process_wallet_outbox):
      1. Débitos huérfanos: PENDING sin resolver, o CONFIRMED sin tirada, de hace más de
         ORPHAN_AFTER → se anulan y se reembolsan.
      2. Créditos y reembolsos PENDING → se reintentan con su misma idempotency_key.
    Seguro si corren varios a la vez (transiciones condicionales). Devuelve un resumen.
    """
    now = now or timezone.now()
    stats = {"orphan_debits_refunded": 0, "delivered": 0, "still_pending": 0}

    orphans = WalletTransaction.objects.filter(
        type=TransactionType.DEBIT, spin__isnull=True, updated_at__lt=now - ORPHAN_AFTER,
        status__in=[TransactionStatus.PENDING, TransactionStatus.CONFIRMED],
    ).select_related("operator", "player_session")
    for debit in orphans:
        if void_and_refund(debit, "Débito huérfano: la tirada no llegó a registrarse.") is not None:
            stats["orphan_debits_refunded"] += 1

    # Reembolsos de débitos anulados que aún no tienen su ROLLBACK registrado.
    for debit in WalletTransaction.objects.filter(
        type=TransactionType.DEBIT, status=TransactionStatus.FAILED, spin__isnull=True,
        updated_at__lt=now - RETRY_AFTER,
    ).exclude(last_error__startswith="InsufficientWalletFunds").select_related("operator", "player_session"):
        base = debit.idempotency_key.rsplit(":", 1)[0]
        if not WalletTransaction.objects.filter(
            operator_id=debit.operator_id, idempotency_key=f"{base}:rollback"
        ).exists():
            refund(debit)

    pending = WalletTransaction.objects.filter(
        type__in=[TransactionType.CREDIT, TransactionType.ROLLBACK],
        status=TransactionStatus.PENDING, updated_at__lt=now - RETRY_AFTER,
    ).select_related("operator", "player_session").order_by("created_at")
    for tx in pending:
        deliver(tx)
        stats["delivered" if tx.status == TransactionStatus.CONFIRMED else "still_pending"] += 1
    return stats
