"""
Versionado de la matemática (S14).

La matemática completa de una versión se describe con un `spec` JSON canónico (rejilla,
modo, bandas, paytable, líneas, wilds, scatters, tiradas gratis, jackpot y tope de
premio) y se identifica por su SHA-256.

Ciclo de vida de una versión:
  - BORRADOR mientras no se ha jugado: las tablas en vivo (SymbolPayout, ReelStrip,
    Payline, ...) se pueden editar y la calibración las ajusta en el sitio.
  - CONGELADA con su primera tirada (`MathModelSnapshot`). Desde entonces los giros se
    juegan SIEMPRE desde la foto, así que una edición posterior de las tablas no cambia
    ni lo que se juega ni lo que se auditó. Cambiar la matemática exige una versión
    nueva (`editable_rtp_config`), con su propia RTPConfiguration; la anterior se cierra.
  - Cualquier tirada se puede reproducir con su foto (`replay_spin`).
"""
import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from app_rtp.models import RTPChangeAudit, RTPConfiguration
from app_rtp.services import RTPConfigError, get_active_rtp_config

from .engine import FreeSpinsSpec, JackpotSpec, SlotEngine, as_multiplier, multiplier_str
from .models import (
    DropJackpot,
    FreeSpinsFeature,
    MathModelSnapshot,
    ReelStrip,
    Spin,
    SymbolPayout,
)

SPEC_SCHEMA = 1


# --------------------------------------------------------------------------- #
# Spec canónico
# --------------------------------------------------------------------------- #
def live_spec(game, math_version):
    """La matemática de `math_version` tal como está AHORA en las tablas en vivo."""
    strips = list(ReelStrip.objects.filter(game=game, math_version=math_version).order_by("reel_index"))
    if len(strips) != game.grid_cols:
        raise ValidationError(
            f"Configuración inválida: se esperan {game.grid_cols} bandas para "
            f"math_version '{math_version}', se encontraron {len(strips)}."
        )
    paytable = sorted(
        [p.symbol.code, p.count, str(p.multiplier)]
        for p in SymbolPayout.objects.filter(game=game).select_related("symbol")
    )
    free_spins = None
    fs = FreeSpinsFeature.objects.filter(game=game, is_active=True).first()
    scatters = sorted(game.symbols.filter(is_scatter=True).values_list("code", flat=True))
    if fs is not None and scatters:  # sin símbolo scatter no hay forma de disparar
        free_spins = {
            "trigger_count": fs.trigger_scatter_count,
            "spins_awarded": fs.spins_awarded,
            # Exacto ("1.5"): antes se guardaba int() y un 1,5 pagaba x1 (S17). Las fotos ya
            # congeladas conservan su valor (la matemática jugada no cambia).
            "multiplier": multiplier_str(fs.multiplier),
            "retrigger": fs.retrigger,
        }
    jackpot = None
    dj = DropJackpot.objects.filter(game=game, is_active=True).first()
    if dj is not None:
        jackpot = {
            "probability": str(dj.trigger_probability),
            "award_amount": dj.award_amount,
            "currency": dj.currency.upper(),
        }
    return {
        "schema": SPEC_SCHEMA,
        "grid": {"cols": game.grid_cols, "rows": game.grid_rows},
        "win_mode": game.win_mode,
        "reels": [list(s.strip) for s in strips],
        "paylines": [list(pl.pattern) for pl in game.paylines.order_by("index")],
        "paytable": paytable,
        "wilds": sorted(game.symbols.filter(is_wild=True).values_list("code", flat=True)),
        "scatters": scatters,
        "free_spins": free_spins,
        "jackpot": jackpot,
        "max_win_multiplier": game.max_win_multiplier or None,
    }


def spec_sha256(spec):
    canonical = json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def engine_from_spec(spec, *, rng=None, currency=None):
    """
    Construye el motor a partir de un spec. `currency`: moneda de la sesión; el jackpot
    (premio fijo en SU moneda) solo se incluye si coincide (S13). Sin moneda
    (simulación, calibración, reproducción) se incluye tal cual.
    """
    jackpot = None
    jp = spec.get("jackpot")
    if jp is not None and (currency is None or jp["currency"] == currency.upper()):
        jackpot = JackpotSpec(
            is_active=True, probability=Decimal(jp["probability"]), award_amount=jp["award_amount"]
        )
    free_spins = None
    fs = spec.get("free_spins")
    if fs is not None:
        free_spins = FreeSpinsSpec(
            is_active=True, scatter_symbols=frozenset(spec["scatters"]),
            trigger_count=fs["trigger_count"], spins_awarded=fs["spins_awarded"],
            multiplier=as_multiplier(fs["multiplier"]), retrigger=fs["retrigger"],
        )
    return SlotEngine(
        reels=spec["reels"],
        rows=spec["grid"]["rows"],
        cols=spec["grid"]["cols"],
        paylines=spec["paylines"],
        win_mode=spec["win_mode"],
        paytable={(code, count): Decimal(mult) for code, count, mult in spec["paytable"]},
        wild_symbols=set(spec["wilds"]),
        jackpot=jackpot,
        free_spins=free_spins,
        max_win_multiplier=spec.get("max_win_multiplier"),
        rng=rng,
    )


# --------------------------------------------------------------------------- #
# Versiones congeladas
# --------------------------------------------------------------------------- #
def snapshot_for(game, math_version):
    return MathModelSnapshot.objects.filter(game=game, math_version=math_version).first()


@transaction.atomic
def freeze_math_version(game, rtp_config):
    """
    Congela la versión de `rtp_config` con la matemática en vivo (idempotente). Bloquea
    la fila de la configuración: así se serializa con una recalibración en curso, que
    bloquea la misma fila antes de tocar las tablas.
    """
    RTPConfiguration.objects.select_for_update().filter(pk=rtp_config.pk).first()
    spec = live_spec(game, rtp_config.math_version)
    snap, _created = MathModelSnapshot.objects.get_or_create(
        game=game, math_version=rtp_config.math_version,
        defaults={"spec": spec, "sha256": spec_sha256(spec)},
    )
    return snap


def frozen_spec(game, rtp_config):
    """La matemática con la que se JUEGA `rtp_config`: su foto (se congela si falta)."""
    snap = snapshot_for(game, rtp_config.math_version) or freeze_math_version(game, rtp_config)
    return snap.spec


def active_spec(game, operator=None):
    """La matemática vigente (la que se juega o se jugará): foto si existe, si no la viva."""
    rtp_config = get_active_rtp_config(game=game, operator=operator)
    snap = snapshot_for(game, rtp_config.math_version)
    return snap.spec if snap is not None else live_spec(game, rtp_config.math_version)


def display_spec(game, operator=None):
    """
    Matemática para ENSEÑAR al jugador (paytable, líneas, rejilla): la que se juega. None
    si el juego no tiene configuración jugable; entonces se muestran las tablas en vivo.
    """
    try:
        return active_spec(game, operator=operator)
    except (RTPConfigError, ValidationError):
        return None


def _is_played(game, math_version):
    return (
        MathModelSnapshot.objects.filter(game=game, math_version=math_version).exists()
        or Spin.objects.filter(game=game, math_version=math_version).exists()
    )


def _next_math_version(game, current):
    used = set(ReelStrip.objects.filter(game=game).values_list("math_version", flat=True))
    used |= set(RTPConfiguration.objects.filter(game=game).values_list("math_version", flat=True))
    m = re.match(r"^(.*?)(\d+)$", current)
    stem, n = (m.group(1), int(m.group(2))) if m else (f"{current}-", 1)
    while True:
        n += 1
        candidate = f"{stem}{n}"[:40]
        if candidate not in used:
            return candidate


@transaction.atomic
def editable_rtp_config(game, *, reason, changed_by=None):
    """
    Devuelve la RTPConfiguration por defecto del juego lista para CAMBIAR su matemática.

    - Versión sin jugar (borrador): la misma, bloqueada; se edita en el sitio.
    - Versión ya jugada: se congela (si es de antes del versionado, con lo que haya en
      vivo), se abre una versión nueva con copia de las bandas y una RTPConfiguration
      nueva SIN certificación, y se cierra la anterior. Queda en RTPChangeAudit.
    Debe llamarse dentro de la misma transacción que aplica el cambio.
    """
    current = get_active_rtp_config(game=game, operator=None)
    current = RTPConfiguration.objects.select_for_update().get(pk=current.pk)
    if not _is_played(game, current.math_version):
        return current

    freeze_math_version(game, current)
    new_version = _next_math_version(game, current.math_version)
    for rs in ReelStrip.objects.filter(game=game, math_version=current.math_version):
        ReelStrip.objects.create(
            game=game, math_version=new_version, reel_index=rs.reel_index, strip=rs.strip
        )
    now = timezone.now()
    new = RTPConfiguration.objects.create(
        game=game, operator=None, name=current.name, target_rtp=current.target_rtp,
        house_margin=current.house_margin, math_version=new_version,
        certification_reference="", is_active=True, effective_from=now,
    )
    current.is_active = False
    current.effective_to = now
    current.save(update_fields=["is_active", "effective_to"])
    RTPChangeAudit.objects.create(
        rtp_configuration=new, changed_by=changed_by,
        old_value={"rtp_configuration": str(current.pk), "math_version": current.math_version,
                   "target_rtp": str(current.target_rtp)},
        new_value={"rtp_configuration": str(new.pk), "math_version": new_version,
                   "target_rtp": str(new.target_rtp)},
        reason=reason,
    )
    return new


# --------------------------------------------------------------------------- #
# Reproducción de tiradas
# --------------------------------------------------------------------------- #
class _StopsRng:
    """Devuelve las paradas registradas; el sorteo del jackpot nunca dispara."""

    def __init__(self, stops):
        self._stops = list(stops)

    def randrange(self, *_args, **_kwargs):
        return self._stops.pop(0)

    def random(self):
        return 1.0  # random() < p es siempre falso: el jackpot se compara aparte


@dataclass
class ReplayResult:
    math_version: str
    sha256: str = ""
    differences: list[str] = field(default_factory=list)

    @property
    def ok(self):
        return not self.differences


def replay_spin(spin):
    """
    Reproduce una tirada con la foto de SU versión y las paradas registradas, y la compara
    con lo guardado: matriz, premios de línea/ways (antes del multiplicador de ronda) y
    disparo de tiradas gratis. El jackpot depende de otro sorteo y no se reproduce.
    """
    result = ReplayResult(math_version=spin.math_version)
    snap = snapshot_for(spin.game, spin.math_version)
    if snap is None:
        result.differences.append(
            f"No hay foto congelada de la versión '{spin.math_version}' (tirada anterior al versionado)."
        )
        return result
    result.sha256 = snap.sha256
    outcome = engine_from_spec(snap.spec, rng=_StopsRng(json.loads(spin.rng_seed))).spin(spin.bet_amount)

    if outcome.matrix != spin.matrix_result:
        result.differences.append(f"matriz: reproducida {outcome.matrix} != guardada {spin.matrix_result}")
    stored_wins = [w for w in spin.winning_lines if "type" not in w]
    replayed_wins = [w for w in outcome.winning_lines_json() if "type" not in w]
    if replayed_wins != stored_wins:
        result.differences.append(f"premios: reproducidos {replayed_wins} != guardados {stored_wins}")
    stored_fs = any(w.get("type") == "FREE_SPINS" for w in spin.winning_lines)
    if outcome.free_spins_triggered != stored_fs:
        result.differences.append(
            f"tiradas gratis: reproducido {outcome.free_spins_triggered} != guardado {stored_fs}"
        )
    return result
