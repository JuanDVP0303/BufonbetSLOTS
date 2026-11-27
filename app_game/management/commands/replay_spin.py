from django.core.management.base import BaseCommand, CommandError

from app_game.mathspec import replay_spin
from app_game.models import Spin


class Command(BaseCommand):
    help = (
        "Reproduce una tirada con la foto congelada de su versión de la matemática y sus "
        "paradas registradas, y la compara con lo guardado (disputas, auditoría, laboratorio)."
    )

    def add_arguments(self, parser):
        parser.add_argument("spin_id", help="UUID de la tirada (Spin.id / SpinAuditLog.spin_id).")

    def handle(self, *args, **opts):
        spin = Spin.objects.select_related("game").filter(pk=opts["spin_id"]).first()
        if spin is None:
            raise CommandError(f"No existe la tirada {opts['spin_id']}.")
        result = replay_spin(spin)
        head = f"Tirada {spin.pk} · {spin.game.slug} · versión {result.math_version} · sha256={result.sha256 or '-'}"
        if not result.ok:
            for d in result.differences:
                self.stderr.write(f"  {d}")
            raise CommandError(f"{head}: la reproducción no coincide con lo registrado.")
        self.stdout.write(self.style.SUCCESS(f"{head}: la reproducción coincide."))
