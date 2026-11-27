from django.core.management.base import BaseCommand, CommandError

from app_audit.chain import verify_audit_chain


class Command(BaseCommand):
    help = (
        "Verifica la cadena de hashes de la auditoría de giros. Sale con error si algún "
        "registro fue alterado o falta en medio. Guarda fuera del sistema el hash de "
        "cabeza que imprime: es lo que permite detectar borrados al final de la cadena."
    )

    def handle(self, *args, **options):
        report = verify_audit_chain()
        for p in report.problems:
            self.stderr.write(f"  #{p.sequence_number} [{p.kind}] {p.detail}")
        summary = (
            f"{report.checked} registros revisados; cabeza #{report.head_sequence} "
            f"hash={report.head_hash or '-'}"
        )
        if not report.ok:
            raise CommandError(f"Cadena de auditoría rota: {len(report.problems)} problemas. {summary}")
        self.stdout.write(self.style.SUCCESS(f"Cadena de auditoría íntegra. {summary}"))
