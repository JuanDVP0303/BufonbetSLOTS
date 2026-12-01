import { useEffect, useRef, useState } from "react";
import { embedExchange, embedSpin, embedState } from "../api/embed";
import { Paytable, Theme } from "../api/play";
import SlotGameCanvas from "../components/SlotGameCanvas";
import { PaytableModal } from "../components/PaytableModal";
import { ApiError } from "../api/client";
import type { SpinResponse } from "../api/spinApi";

/**
 * Página del IFRAME (modo proveedor). El operador embebe:
 *   <iframe src="https://<proveedor>/embed?t=<token de lanzamiento>">
 * Aquí NO hay login ni navegación. El token de la URL es de LANZAMIENTO (un solo uso):
 * se quita de la URL al instante y se canjea por el de JUEGO, que vive en memoria (y en
 * sessionStorage, solo para sobrevivir a una recarga del iframe). Luego el juego se
 * autocarga desde /embed/state y tira por /embed/spin. Pantalla completa.
 */
const PLAY_TOKEN_KEY = "slot_embed_play_token";

/** Lee el token de lanzamiento de la URL y lo borra de ella (y del historial). Se captura
 *  una sola vez por carga de la página: en desarrollo React renderiza dos veces y el
 *  segundo render ya encontraría la URL limpia. */
let capturedLaunchToken: string | null = null;
function takeLaunchToken(): string {
  if (capturedLaunchToken !== null) return capturedLaunchToken;
  const params = new URLSearchParams(window.location.search);
  const token = params.get("t") || params.get("token") || "";
  if (token) {
    params.delete("t");
    params.delete("token");
    const rest = params.toString();
    window.history.replaceState(null, "", window.location.pathname + (rest ? `?${rest}` : ""));
  }
  capturedLaunchToken = token;
  return token;
}

/** Un canje por token aunque el efecto se ejecute dos veces (StrictMode en desarrollo). */
const exchanges = new Map<string, Promise<string>>();
function exchangeOnce(launch: string): Promise<string> {
  let p = exchanges.get(launch);
  if (!p) {
    p = embedExchange(launch).then((r) => {
      sessionStorage.setItem(PLAY_TOKEN_KEY, r.session_token);
      return r.session_token;
    });
    exchanges.set(launch, p);
  }
  return p;
}

export default function EmbedPage() {
  const launchToken = useRef(takeLaunchToken());
  const [sessionToken, setSessionToken] = useState("");

  const [ready, setReady] = useState(false);
  const [theme, setTheme] = useState<Theme | null>(null);
  const [grid, setGrid] = useState<{ cols: number; rows: number } | null>(null);
  const [balance, setBalance] = useState(0);
  const [bet, setBet] = useState(100);
  const [betInfo, setBetInfo] = useState<{ min: number; max: number; levels: number[] }>({
    min: 1, max: 1_000_000, levels: [],
  });
  const [currency, setCurrency] = useState("USD");
  const [curSymbol, setCurSymbol] = useState("$");
  const [curExponent, setCurExponent] = useState(2);
  const [paytable, setPaytable] = useState<Paytable | null>(null);
  const [showHelp, setShowHelp] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lowBalance, setLowBalance] = useState(false);

  useEffect(() => {
    let active = true;
    async function boot() {
      try {
        let token = "";
        const launch = launchToken.current;
        if (launch) {
          try {
            token = await exchangeOnce(launch);
          } catch (err) {
            // Token ya canjeado (recarga del iframe con la misma URL): vale el guardado.
            token = sessionStorage.getItem(PLAY_TOKEN_KEY) || "";
            if (!token) throw err;
          }
        } else {
          token = sessionStorage.getItem(PLAY_TOKEN_KEY) || "";
        }
        if (!token) {
          if (active) setError("Falta el token de sesión en la URL del iframe.");
          return;
        }
        if (!active) return;
        setSessionToken(token);
        const r = await embedState(token);
        if (!active) return;
        setTheme(r.theme);
        setGrid(r.grid);
        setBalance(r.balance);
        setBet(r.bet.default);
        setBetInfo({ min: r.bet.min, max: r.bet.max, levels: r.bet.levels });
        setCurrency(r.currency);
        setCurSymbol(r.currency_detail?.symbol ?? "$");
        setCurExponent(r.currency_detail?.exponent ?? 2);
        setPaytable(r.paytable);
        setReady(true);
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : "No se pudo cargar el juego");
      }
    }
    boot();
    return () => { active = false; };
  }, []);

  const spin = async (amount: number): Promise<SpinResponse> => {
    const r = await embedSpin(sessionToken, amount);
    if (typeof r.balance === "number") setBalance(r.balance);
    return r;
  };

  // Saldo insuficiente (HTTP 402): muestra un modal amable en vez del error rojo del
  // canvas. Devuelve true para que la escena NO pinte su mensaje genérico.
  const handleSpinError = (err: unknown): boolean => {
    if (err instanceof ApiError && (err.status === 402 || err.code === "insufficient_funds")) {
      setLowBalance(true);
      return true;
    }
    return false;
  };

  return (
    <div className="play-shell">
      {/* El acceso a las combinaciones ganadoras vive DENTRO del juego (footer de
          Phaser, junto a AUTO/TURBO) — ver onShowPaytable abajo. */}
      <main className="play-canvas-wrap">
        {error && <div className="center error">{error}</div>}
        {!error && !ready && <div className="center muted">Cargando juego…</div>}
        {ready && (
          <SlotGameCanvas
            spin={spin}
            betAmount={bet}
            onBalance={setBalance}
            onSpinError={handleSpinError}
            onShowPaytable={() => setShowHelp(true)}
            theme={theme ?? undefined}
            grid={grid ?? undefined}
            balance={balance}
            currency={currency}
            currencySymbol={curSymbol}
            currencyExponent={curExponent}
            betLevels={betInfo.levels}
            betMin={betInfo.min}
            betMax={betInfo.max}
          />
        )}
      </main>
      {showHelp && paytable && (
        <PaytableModal paytable={paytable} onClose={() => setShowHelp(false)} />
      )}
      {lowBalance && (
        <div className="lowbal-overlay" onClick={() => setLowBalance(false)}>
          <div className="lowbal-card" onClick={(e) => e.stopPropagation()}>
            <div className="lowbal-icon">💰</div>
            <h3>Saldo insuficiente</h3>
            <p>No tienes saldo para esta apuesta. Recarga tu cuenta para seguir jugando.</p>
            <p className="lowbal-balance">
              Saldo actual: <b>{curSymbol}{(balance / 10 ** curExponent).toLocaleString(undefined, {
                minimumFractionDigits: curExponent, maximumFractionDigits: curExponent,
              })} {currency}</b>
            </p>
            <button className="btn primary lowbal-btn" onClick={() => setLowBalance(false)}>
              Entendido
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
