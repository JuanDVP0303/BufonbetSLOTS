"""
Juego mínimo y DETERMINISTA para tests de servicios/API (no es la matemática real).

Rejilla 3x3, modo LINES con UNA sola línea (la central), así el premio es exactamente
`multiplicador x apuesta`. Los tres rodillos usan la misma banda; con una parada k cada
rodillo muestra [STRIP[k], STRIP[k+1], STRIP[k+2]] (filas 0, 1, 2).
"""
import random
import threading
import time
import uuid
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from app_game.models import (
    FreeSpinsFeature,
    Game,
    GameBetProfile,
    Payline,
    ReelStrip,
    Symbol,
    SymbolPayout,
    WinMode,
)
from app_game.services import execute_internal_spin, execute_spin
from app_rtp.models import RTPConfiguration
from common.models import Currency

STRIP = ["S", "B", "B", "B", "A", "B", "B", "B"]
STOP_TRIGGER = 0   # [S, B, B] en cada rodillo -> 3 scatters (fila 0), sin premio
STOP_LINE_WIN = 3  # [B, A, B] en cada rodillo -> línea central A-A-A
STOP_NOTHING = 5   # [B, B, B] -> sin premio ni scatter
LINE_MULT = 5      # A x3 paga 5 x apuesta (una sola línea => apuesta por línea = apuesta)

MIN_BET = 10
MAX_BET = 10_000
BET_LEVELS = [10, 100, 1000]


class ScriptedRng(random.Random):
    """RNG de test: devuelve las paradas indicadas, en orden (una por rodillo).

    `delay` (s) se duerme en la PRIMERA parada: ensancha la ventana entre leer el estado
    de la sesión y escribirlo, para provocar carreras en los tests de concurrencia.
    """

    def __init__(self, stops, delay=0.0):
        super().__init__(0)
        self._stops = list(stops)
        self._delay = delay
        self._lock = threading.Lock()

    def randrange(self, *args, **kwargs):
        with self._lock:
            first = self._delay and len(self._stops) == 3
            stop = self._stops.pop(0)
        if first:
            time.sleep(self._delay)
        return stop


def stops(stop, cols=3, delay=0.0):
    return ScriptedRng([stop] * cols, delay=delay)


def make_fs_game(*, slug="fs-test", max_win_multiplier=1000, retrigger=False, spins_awarded=2):
    Currency.objects.get_or_create(code="USD", defaults={"name": "US Dollar", "exponent": 2, "symbol": "$"})
    game = Game.objects.create(
        name="FS Test", slug=slug, grid_cols=3, grid_rows=3, win_mode=WinMode.LINES,
        max_win_multiplier=max_win_multiplier,
    )
    syms = {
        code: Symbol.objects.create(game=game, code=code, name=code, is_scatter=(code == "S"))
        for code in ("A", "B", "S")
    }
    Payline.objects.create(game=game, index=0, pattern=[1, 1, 1])
    SymbolPayout.objects.create(game=game, symbol=syms["A"], count=3, multiplier=Decimal(LINE_MULT))
    for i in range(3):
        ReelStrip.objects.create(game=game, math_version="v1", reel_index=i, strip=STRIP)
    RTPConfiguration.objects.create(
        game=game, operator=None, name="default", target_rtp=Decimal("0.95"),
        house_margin=Decimal("0.05"), math_version="v1", is_active=True,
        effective_from=timezone.now() - timedelta(days=1),
    )
    GameBetProfile.objects.create(
        game=game, currency="USD", min_bet=MIN_BET, max_bet=MAX_BET, default_bet=MIN_BET,
        bet_levels=BET_LEVELS, is_active=True,
    )
    FreeSpinsFeature.objects.create(
        game=game, is_active=True, trigger_scatter_count=3, spins_awarded=spins_awarded,
        multiplier=Decimal("1"), retrigger=retrigger,
    )
    return game


def do_spin(game_session, bet, rng):
    """Giro por el servicio que corresponde a la sesión (operador o jugador interno)."""
    if game_session.player_session_id:
        return execute_spin(
            game_session=game_session, bet_amount=bet,
            idempotency_key=f"test-{uuid.uuid4()}", rng=rng,
        )
    return execute_internal_spin(game_session=game_session, bet_amount=bet, rng=rng)
