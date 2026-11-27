"""
Verificación de la cadena de auditoría (S8).

Recorre SpinAuditLog en orden de secuencia y comprueba dos cosas en cada registro:
  - "content": record_hash coincide con el hash recalculado de su contenido (nadie lo
    modificó por debajo del modelo, p. ej. con UPDATE directo).
  - "link": prev_hash coincide con el record_hash del registro anterior (no se borró ni
    se intercaló nada en medio).

Límite: borrar los ÚLTIMOS registros no deja rastro dentro de la propia cadena. Para
detectarlo, guarda fuera del sistema (WORM, ticket, correo firmado) el `head_hash` que
devuelve esta verificación y compáralo en la siguiente.
"""
from dataclasses import dataclass, field

from .models import SpinAuditLog


@dataclass
class ChainProblem:
    sequence_number: int
    kind: str  # "content" | "link"
    detail: str


@dataclass
class ChainReport:
    checked: int = 0
    head_sequence: int | None = None
    head_hash: str = ""
    problems: list[ChainProblem] = field(default_factory=list)

    @property
    def ok(self):
        return not self.problems


def verify_audit_chain(*, chunk_size=2000, max_problems=100):
    report = ChainReport()
    prev_hash = ""
    for rec in SpinAuditLog.objects.order_by("sequence_number").iterator(chunk_size=chunk_size):
        report.checked += 1
        if rec.prev_hash != prev_hash:
            report.problems.append(ChainProblem(
                rec.sequence_number, "link",
                "prev_hash no coincide con el registro anterior (borrado o intercalado).",
            ))
        if rec.compute_record_hash() != rec.record_hash:
            report.problems.append(ChainProblem(
                rec.sequence_number, "content", "El contenido no coincide con su record_hash.",
            ))
        prev_hash = rec.record_hash
        report.head_sequence, report.head_hash = rec.sequence_number, rec.record_hash
        if len(report.problems) >= max_problems:
            break
    return report
