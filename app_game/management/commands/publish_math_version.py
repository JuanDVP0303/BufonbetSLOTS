"""
Publica como versión NUEVA las ediciones hechas a mano (admin de Django, scripts) sobre
la matemática de un casino cuya versión vigente ya se jugó (S14).

Una versión jugada está congelada: sus giros se juegan desde la foto, así que editar las
tablas en vivo no cambia nada hasta publicar. Sin --yes solo informa (y sale con error si
hay cambios sin publicar, útil como comprobación periódica).
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from app_game.mathspec import editable_rtp_config, live_spec, snapshot_for, spec_sha256
from app_game.models import Game
from app_rtp.services import get_active_rtp_config


class Command(BaseCommand):
    help = "Publica como versión nueva los cambios en vivo de la matemática de un casino ya jugado."

    def add_arguments(self, parser):
        parser.add_argument("slug", help="Slug del casino.")
        parser.add_argument("--yes", action="store_true", help="Publica de verdad (sin esto solo informa).")
        parser.add_argument("--reason", default="Publicación de cambios en vivo de la matemática.",
                            help="Motivo que queda en RTPChangeAudit.")

    def handle(self, *args, **opts):
        game = Game.objects.filter(slug=opts["slug"]).first()
        if game is None:
            raise CommandError(f"No existe un casino con slug '{opts['slug']}'.")
        cfg = get_active_rtp_config(game=game, operator=None)
        snap = snapshot_for(game, cfg.math_version)
        if snap is None:
            self.stdout.write(
                f"Versión {cfg.math_version} en borrador (aún no jugada): los cambios en vivo "
                f"ya cuentan y se congelarán con la primera tirada. Nada que publicar."
            )
            return
        live = live_spec(game, cfg.math_version)
        if spec_sha256(live) == snap.sha256:
            self.stdout.write(f"Versión {cfg.math_version}: sin cambios respecto a la foto congelada.")
            return

        changed = sorted(k for k in set(live) | set(snap.spec) if live.get(k) != snap.spec.get(k))
        summary = f"Versión {cfg.math_version} jugada con cambios sin publicar en: {', '.join(changed)}."
        if not opts["yes"]:
            raise CommandError(f"{summary} Añade --yes para publicarlos como versión nueva.")

        with transaction.atomic():
            new = editable_rtp_config(game, reason=opts["reason"])
        self.stdout.write(self.style.SUCCESS(
            f"{summary} Publicada la versión {new.math_version} (sin certificar; se congela con "
            f"su primera tirada). La {cfg.math_version} queda cerrada."
        ))
