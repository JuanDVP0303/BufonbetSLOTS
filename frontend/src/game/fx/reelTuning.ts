/**
 * Ajuste de la física de los rodillos (cómo se ANIMA el giro; el resultado lo decide
 * siempre el servidor). Tiempos en ms, velocidades en símbolos por segundo y
 * distancias en símbolos. Un bloque por diseño (escritorio y móvil).
 */
export interface ReelTuning {
  /** Amago hacia atrás antes de arrancar (sensación de "carga" del carrete). */
  windupMs: number;
  windupSpeed: number;
  /** Rampa de aceleración hasta la velocidad de crucero. */
  accelMs: number;
  cruise: number;
  turboMult: number;
  /** Tiempo mínimo de giro aunque el servidor responda al instante. */
  minSpinMs: number;
  turboMinSpinMs: number;
  /** Escalonado entre la parada de un rodillo y el siguiente. */
  staggerMs: number;
  turboStaggerMs: number;
  /** Duración aproximada del frenado (se ajusta para no cambiar de golpe la velocidad). */
  decelMs: number;
  turboDecelMs: number;
  /** Se pasa un poco del objetivo y vuelve (peso del carrete). */
  overshoot: number;
  turboOvershoot: number;
  settleMs: number;
  turboSettleMs: number;
  /** Parada inmediata al volver a pulsar GIRAR (slam stop). */
  slamMs: number;
  /** Rodillo en tensión (anticipación de free spins): gira más rápido y frena más lento. */
  anticipationMs: number;
  turboAnticipationMs: number;
  anticipationSpeedMult: number;
  anticipationDecelMult: number;
  /** Por encima de esta velocidad se dibuja la textura desenfocada. */
  blurMinSpeed: number;
  /** Aplastamiento del rodillo al aterrizar (1 = nada). */
  landSquash: number;
  turboLandSquash: number;
}

export const REEL_TUNING: { desktop: ReelTuning; mobile: ReelTuning } = {
  desktop: {
    windupMs: 150,
    windupSpeed: 3.2,
    accelMs: 260,
    cruise: 27,
    turboMult: 1.5,
    minSpinMs: 750,
    turboMinSpinMs: 260,
    staggerMs: 170,
    turboStaggerMs: 45,
    decelMs: 430,
    turboDecelMs: 210,
    overshoot: 0.24,
    turboOvershoot: 0.06,
    settleMs: 180,
    turboSettleMs: 90,
    slamMs: 170,
    anticipationMs: 1700,
    turboAnticipationMs: 850,
    anticipationSpeedMult: 1.3,
    anticipationDecelMult: 2.1,
    blurMinSpeed: 9,
    landSquash: 0.93,
    turboLandSquash: 0.98,
  },
  mobile: {
    windupMs: 130,
    windupSpeed: 3,
    accelMs: 230,
    cruise: 30,
    turboMult: 1.55,
    minSpinMs: 700,
    turboMinSpinMs: 240,
    staggerMs: 210,
    turboStaggerMs: 55,
    decelMs: 420,
    turboDecelMs: 200,
    overshoot: 0.26,
    turboOvershoot: 0.08,
    settleMs: 170,
    turboSettleMs: 90,
    slamMs: 160,
    anticipationMs: 1600,
    turboAnticipationMs: 800,
    anticipationSpeedMult: 1.3,
    anticipationDecelMult: 2.1,
    blurMinSpeed: 9,
    landSquash: 0.94,
    turboLandSquash: 0.98,
  },
};
