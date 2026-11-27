"""
Cron de la billetera seamless (S7). Ejecútalo cada minuto, p. ej.:

    * * * * *  cd /home/deploy/bufonbet && venv/bin/python manage.py process_wallet_outbox

- Reintenta los CRÉDITOS (premios) y REEMBOLSOS pendientes con su misma idempotency_key
  hasta que el operador los confirme.
- Reembolsa los débitos huérfanos: cobrados (o sin resolver) cuya tirada no llegó a
  registrarse porque la petición murió a medias.
Es seguro ejecutarlo varias veces a la vez.
"""
from django.core.management.base import BaseCommand

from app_game.settlement import ALERT_AFTER_ATTEMPTS, process_outbox
from app_wallet_integration.models import TransactionStatus, TransactionType, WalletTransaction


class Command(BaseCommand):
    help = "Reintenta créditos y reembolsos pendientes y reembolsa débitos huérfanos (cron)."

    def handle(self, *args, **options):
        stats = process_outbox()
        stuck = WalletTransaction.objects.filter(
            type__in=[TransactionType.CREDIT, TransactionType.ROLLBACK],
            status=TransactionStatus.PENDING, attempts__gte=ALERT_AFTER_ATTEMPTS,
        ).count()
        self.stdout.write(
            f"{stats['orphan_debits_refunded']} débitos huérfanos reembolsados, "
            f"{stats['delivered']} entregados, {stats['still_pending']} siguen pendientes"
            + (f" ({stuck} con {ALERT_AFTER_ATTEMPTS}+ intentos: revisar con el operador)" if stuck else "")
            + "."
        )
