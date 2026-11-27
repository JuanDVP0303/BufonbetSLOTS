"""
Borra un casino (juego) por slug.

Un casino con giros NO se borra nunca: sus giros y su auditoría son el historial de
jugadas que exige el regulador (Coljuegos, SEGOB) durante años. En ese caso el comando
lo DESACTIVA (deja de ofrecerse y no admite lanzamientos nuevos) y conserva todo.
Solo un casino sin ningún giro ni registro de auditoría se borra de verdad.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from app_audit.models import SpinAuditLog
from app_rtp.models import RTPConfiguration

from app_game.models import Game, GameSession, Spin


class Command(BaseCommand):
    help = "Borra un casino sin giros; si tiene giros, lo desactiva y conserva su auditoría."

    def add_arguments(self, parser):
        parser.add_argument("slug", help="Slug del casino a borrar.")

    def handle(self, *args, **opts):
        slug = opts["slug"]
        try:
            game = Game.objects.get(slug=slug)
        except Game.DoesNotExist:
            raise CommandError(f"No existe un casino con slug '{slug}'.")

        spins = Spin.objects.filter(game=game).count()
        audited = SpinAuditLog.objects.filter(game_id=game.id).count()
        if spins or audited:
            game.is_active = False
            game.save(update_fields=["is_active"])
            self.stdout.write(self.style.WARNING(
                f"Casino '{slug}' DESACTIVADO, no borrado: tiene {spins} giros y {audited} "
                f"registros de auditoría, que se conservan."
            ))
            return

        with transaction.atomic():
            GameSession.objects.filter(game=game).delete()  # sin giros: seguro
            RTPConfiguration.objects.filter(game=game).delete()
            game.delete()  # cascada: símbolos, pagos, bandas, líneas, apuestas, etc.

        self.stdout.write(self.style.SUCCESS(f"Casino '{slug}' borrado."))
