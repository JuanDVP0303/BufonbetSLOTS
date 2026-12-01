import Phaser from "phaser";
import { SYMBOLS, SYMBOL_LABEL, SYMBOL_COLOR, TEX } from "./constants";
import { BLUR_SUFFIX } from "./fx/motionBlur";
import { REEL_TUNING, type ReelTuning } from "./fx/reelTuning";

interface Cell {
  container: Phaser.GameObjects.Container;
  frame: Phaser.GameObjects.Image; // marco/casilla siempre visible
  bg: Phaser.GameObjects.Image; // fondo de color (solo placeholder)
  sprite: Phaser.GameObjects.Image; // imagen del tema (si el símbolo la tiene)
  label: Phaser.GameObjects.Text;
  // Caché de lo último pintado: render() solo llama a setCell() si cambia el símbolo
  // o el desenfoque.
  sym?: string;
  blur?: boolean;
}

/** Opciones del modo escritorio. */
export interface ReelOptions {
  // false = sin máscara propia: la escena enmascara TODOS los carretes con una sola
  // máscara (1 pasada de stencil por frame en vez de una por carrete).
  ownMask?: boolean;
  // Sufijo de la textura horneada (sombra/contorno, ver desktop/assetsDesktop.ts). Si
  // `sym-X<sufijo>` existe, se usa en vez de `sym-X`.
  textureSuffix?: string;
  // Escala del símbolo = "contain" en la celda × este factor. Sin definir = ajuste
  // por área (móvil).
  symbolScale?: number;
  // Con símbolos más grandes que la celda, las celdas de fuera de la ventana
  // asomarían un borde en reposo: se ocultan con el carrete parado.
  hideEdgeCellsAtRest?: boolean;
}

/** Cómo frena un carrete. */
export interface StopOptions {
  /** Cuánto sigue girando antes de empezar a frenar (ms desde ahora). */
  delayMs: number;
  /** Rodillo en tensión: sigue girando más rápido un rato y frena más lento. */
  anticipation?: boolean;
  /** Se llama cuando empieza la fase de tensión (para luces y sonido). */
  onAnticipationStart?: () => void;
}

type Phase = "idle" | "windup" | "accel" | "cruise" | "anticipate" | "decel" | "settle";

interface StopRequest extends StopOptions {
  target: string[];
  at: number; // ms del reloj del giro
  resolve: () => void;
  promise: Promise<void>;
}

const easeInOutSine = (t: number) => -(Math.cos(Math.PI * t) - 1) / 2;

/**
 * Un carrete (columna) de cualquier rejilla. Modelo de "banda virtual" con FÍSICA
 * POR FOTOGRAMA (sin tweens en el giro):
 *
 *   windup → accel → cruise → (anticipate) → decel → settle → idle
 *
 * - Los símbolos CAEN (la posición crece hacia abajo).
 * - El frenado arranca con la MISMA velocidad que llevaba el carrete (curva cúbica con
 *   velocidad inicial igualada): ni se congela ni da saltos. Se pasa un poco del
 *   objetivo y vuelve a su sitio.
 * - Cada carrete sigue girando hasta su turno de parada: el escalonado es real.
 * - Con velocidad alta se dibuja la textura desenfocada (fx/motionBlur), que se va
 *   aclarando sola al frenar.
 */
export class Reel {
  private scene: Phaser.Scene;
  private container: Phaser.GameObjects.Container;
  private cells: Cell[] = [];
  private strip: string[] = [];
  private readonly L = 64;

  /** Posición en símbolos (crece hacia abajo). */
  public position = 0;
  private rows: number;
  private size: number; // ANCHO de columna/celda
  private cellH: number; // ALTO de celda
  private anticipationOverlay?: Phaser.GameObjects.Image;
  private anticipationTween?: Phaser.Tweens.Tween;
  private maskG?: Phaser.GameObjects.Graphics;
  private textureSuffix?: string;
  private symbolScale?: number;
  private hideEdgeCellsAtRest = false;
  private lastRenderedPos = Number.NaN;
  private dirty = true;

  // --- Física del giro ---
  private phase: Phase = "idle";
  private v = 0; // símbolos/s (positivo = caen)
  private phaseT = 0; // ms en la fase actual
  private clock = 0; // ms desde startSpin()
  private turboActive = false;
  private stopReq?: StopRequest;
  private slamReq = false;
  private decel?: { from: number; dist: number; T: number; land: number; settleMs: number; overshoot: number };
  private landing?: StopRequest;

  constructor(
    scene: Phaser.Scene,
    x: number,
    topY: number,
    private colIndex: number,
    rows: number,
    symbolSize: number,
    // Códigos REALES del casino para la banda de relleno (los que tienen imagen).
    blurPool?: string[],
    // Sin marco por celda (los símbolos "flotan" sobre el panel compartido).
    private flatCells = false,
    // Sombra/contorno del arte y encaje por área.
    private symbolFx = false,
    // Diseño móvil: su propio ajuste de física (REEL_TUNING.mobile) y preFX por sprite.
    private mobile = false,
    // Alto de celda si es distinto del ancho (celdas 4:5 en móvil).
    cellH: number = symbolSize,
    opts: ReelOptions = {}
  ) {
    this.scene = scene;
    this.rows = rows;
    this.size = symbolSize;
    this.cellH = cellH;
    this.textureSuffix = opts.textureSuffix;
    this.symbolScale = opts.symbolScale;
    this.hideEdgeCellsAtRest = !!opts.hideEdgeCellsAtRest;
    this.container = scene.add.container(x, topY);

    const pool = blurPool && blurPool.length ? blurPool : (SYMBOLS as unknown as string[]);
    for (let i = 0; i < this.L; i++) {
      this.strip.push(Phaser.Utils.Array.GetRandom(pool));
    }

    const artRatio = this.symbolFx ? 0.86 : 0.9;
    const artW = Math.round(this.size * artRatio);
    const artH = Math.round(this.cellH * artRatio);
    const fontSize = `${Math.round(Math.min(this.size, this.cellH) * 0.4)}px`;
    for (let i = 0; i < rows + 2; i++) {
      const frame = scene.add
        .image(0, 0, TEX.cellFrame)
        .setDisplaySize(this.size, this.cellH)
        .setVisible(!this.flatCells);
      const bg = scene.add.image(0, 0, TEX.cell).setDisplaySize(artW, artH).setVisible(false);
      const sprite = scene.add.image(0, 0, TEX.cell).setDisplaySize(artW, artH).setVisible(false);
      const label = scene.add
        .text(0, 0, "", {
          fontFamily: "Arial, sans-serif",
          fontSize,
          fontStyle: "bold",
          color: "#0b0f1a",
        })
        .setOrigin(0.5);
      if (this.symbolFx) {
        // Móvil: halo oscuro fino + sombra suave por preFX. Escritorio: ya horneados en
        // la textura (sin preFX, que re-renderiza el sprite en cada frame).
        if (!this.textureSuffix) {
          sprite.preFX?.addShadow(0, 0.06, 0.04, 1, 0x000000, 6, 0.5);
          sprite.preFX?.addGlow(0x1a0f05, 0.5, 0, false, 0.08, 4);
        }
        label.setShadow(0, 3, "#000000", 5, true, true);
      }
      const cell = scene.add.container(this.size / 2, 0, [frame, bg, sprite, label]);
      this.container.add(cell);
      this.cells.push({ container: cell, frame, bg, sprite, label });
    }

    if (opts.ownMask !== false) {
      const maskG = scene.make.graphics({});
      maskG.fillStyle(0xffffff);
      maskG.fillRect(x, topY, this.size, rows * this.cellH);
      this.container.setMask(maskG.createGeometryMask());
      this.maskG = maskG;
    }

    this.render();
  }

  /** Contenedor del carrete (para que la escena lo agrupe bajo una máscara común). */
  get root(): Phaser.GameObjects.Container {
    return this.container;
  }

  /** true mientras el carrete se mueve (desde startSpin hasta que aterriza). */
  get isSpinning(): boolean {
    return this.phase !== "idle";
  }

  /** Velocidad actual en símbolos/s (para efectos que dependen del giro). */
  get speed(): number {
    return this.v;
  }

  private tuning(): ReelTuning {
    return this.mobile ? REEL_TUNING.mobile : REEL_TUNING.desktop;
  }

  /** Reposiciona/redimensiona el carrete SIN recrearlo (resize de ventana). */
  layout(x: number, topY: number, size: number, cellH: number) {
    this.size = size;
    this.cellH = cellH;
    this.container.setPosition(x, topY);
    const artRatio = this.symbolFx ? 0.86 : 0.9;
    const artW = Math.round(size * artRatio);
    const artH = Math.round(cellH * artRatio);
    const fontSize = Math.round(Math.min(size, cellH) * 0.4);
    for (const cell of this.cells) {
      cell.container.x = size / 2;
      cell.frame.setDisplaySize(size, cellH);
      cell.bg.setDisplaySize(artW, artH);
      cell.label.setFontSize(fontSize);
    }
    if (this.maskG) {
      this.maskG.clear();
      this.maskG.fillStyle(0xffffff);
      this.maskG.fillRect(x, topY, size, this.rows * cellH);
    }
    if (this.anticipationOverlay) {
      const h = this.rows * cellH;
      this.anticipationOverlay.setPosition(size / 2, h / 2).setDisplaySize(size * 1.5, h * 1.2);
    }
    this.dirty = true;
    this.render();
  }

  private setCell(cell: Cell, symbol: string, blur: boolean) {
    const texKey = `sym-${symbol}`;
    const artRatio = this.symbolFx ? 0.86 : 0.9;
    const artW = Math.round(this.size * artRatio);
    const artH = Math.round(this.cellH * artRatio);
    if (this.scene.textures.exists(texKey)) {
      const src = this.scene.textures.get(texKey).getSourceImage();
      // Ajuste: escritorio "contain" × symbolScale; móvil por ÁREA (un símbolo angosto
      // se ve tan grande como uno ancho), con tope un 10 % por encima del alto de celda.
      const heightFit = artH / src.height;
      const areaFit = artH / Math.sqrt(src.width * src.height);
      const maxFit = (this.cellH * 1.1) / src.height;
      // Nunca más ancho que la columna: la máscara lo recortaría.
      const widthCap = (this.size * 1.02) / src.width;
      const fitScale = this.symbolScale
        ? Math.min(this.size / src.width, this.cellH / src.height) * this.symbolScale
        : this.symbolFx
          ? Math.min(Math.max(heightFit, areaFit), maxFit, widthCap)
          : Math.min(artW / src.width, artH / src.height);
      // Textura a dibujar: horneada (escritorio) y, girando rápido, su versión
      // desenfocada. `bakeScale` = px horneados por px del original.
      let drawKey = texKey;
      if (this.textureSuffix && this.scene.textures.exists(texKey + this.textureSuffix)) {
        drawKey = texKey + this.textureSuffix;
      }
      if (blur && this.scene.textures.exists(drawKey + BLUR_SUFFIX)) drawKey += BLUR_SUFFIX;
      const data = (this.scene.textures.get(drawKey) as unknown as { customData?: { bakeScale?: number } }).customData;
      const bakeMul = 1 / (data?.bakeScale ?? 1);
      const sy = blur ? 1.04 : 1;
      cell.sprite
        .setTexture(drawKey)
        .setScale(fitScale * bakeMul, fitScale * sy * bakeMul)
        .setAlpha(1)
        .setVisible(true);
      cell.bg.setVisible(false);
      cell.label.setVisible(false);
    } else {
      cell.bg.setVisible(true).setTint(SYMBOL_COLOR[symbol] ?? 0xffffff).setAlpha(blur ? 0.7 : 1);
      cell.label.setVisible(true).setText(SYMBOL_LABEL[symbol] ?? symbol).setAlpha(blur ? 0.55 : 1);
      cell.label.setColor(symbol === "WILD" ? "#7a4f00" : "#0b0f1a");
      cell.sprite.setVisible(false);
    }
  }

  private idx(k: number): number {
    return ((k % this.L) + this.L) % this.L;
  }

  /**
   * Celda j (0..rows+1) muestra la banda en k = base + 1 - j, con fila visual
   * (frac + j - 1): j=0 entra por arriba, j=1..rows son las filas visibles en reposo
   * y j=rows+1 queda por debajo. En reposo, la fila r muestra strip[base - r].
   */
  render() {
    if (!this.dirty && this.position === this.lastRenderedPos) return;
    this.lastRenderedPos = this.position;
    const base = Math.floor(this.position);
    const frac = this.position - base;
    const atRest = frac === 0 && this.phase === "idle";
    const blur = this.phase !== "idle" && Math.abs(this.v) >= this.tuning().blurMinSpeed;
    const last = this.cells.length - 1;
    for (let j = 0; j < this.cells.length; j++) {
      const cell = this.cells[j];
      cell.container.y = (frac + j - 1) * this.cellH + this.cellH / 2;
      if (this.hideEdgeCellsAtRest) cell.container.setVisible(!(atRest && (j === 0 || j === last)));
      const symbol = this.strip[this.idx(base + 1 - j)];
      if (this.dirty || cell.sym !== symbol || cell.blur !== blur) {
        this.setCell(cell, symbol, blur);
        cell.sym = symbol;
        cell.blur = blur;
      }
    }
    this.dirty = false;
  }

  // ------------------------------------------------------------------ //
  // Giro
  // ------------------------------------------------------------------ //
  setTurbo(on: boolean) {
    this.turboActive = on;
  }

  startSpin() {
    this.container.setScale(1);
    this.phase = "windup";
    this.phaseT = 0;
    this.clock = 0;
    this.v = 0;
    this.stopReq = undefined;
    this.landing = undefined;
    this.decel = undefined;
    this.slamReq = false;
    this.dirty = true;
  }

  /**
   * Programa la parada en `target` (de arriba abajo). El carrete sigue girando
   * `delayMs` y luego frena. Idempotente por giro: una segunda llamada devuelve la
   * misma promesa. Se resuelve cuando el carrete aterriza.
   */
  scheduleStop(target: string[], opts: StopOptions): Promise<void> {
    if (this.stopReq) return this.stopReq.promise;
    if (this.landing) return this.landing.promise;
    if (this.phase === "idle") {
      // Sin giro en curso (p. ej. tras un error): se coloca directamente.
      this.placeAt(Math.floor(this.position), target);
      return Promise.resolve();
    }
    let resolve!: () => void;
    const promise = new Promise<void>((r) => (resolve = r));
    this.stopReq = { ...opts, target, at: this.clock + Math.max(0, opts.delayMs), resolve, promise };
    if (this.slamReq) this.beginDecel("slam");
    return promise;
  }

  /** Parada inmediata (slam stop): frena YA, sin anticipación. */
  slam() {
    this.slamReq = true;
    if (this.stopReq && this.phase !== "decel" && this.phase !== "settle") this.beginDecel("slam");
  }

  update(dtMs: number) {
    if (this.phase === "idle") return;
    // Un frame largo (pestaña en segundo plano) no debe teletransportar el carrete.
    const dt = Math.min(dtMs, 50);
    this.clock += dt;
    this.phaseT += dt;
    const tn = this.tuning();
    const turbo = this.turboActive;
    const cruise = tn.cruise * (turbo ? tn.turboMult : 1);

    switch (this.phase) {
      case "windup": {
        const dur = turbo ? tn.windupMs * 0.5 : tn.windupMs;
        const k = Math.min(1, this.phaseT / dur);
        this.v = -tn.windupSpeed * Math.sin(Math.PI * k);
        if (k >= 1) this.enter("accel");
        break;
      }
      case "accel": {
        const dur = turbo ? tn.accelMs * 0.6 : tn.accelMs;
        const k = Math.min(1, this.phaseT / dur);
        this.v = cruise * k * k;
        if (k >= 1) this.enter("cruise");
        break;
      }
      case "cruise": {
        this.v = cruise;
        const req = this.stopReq;
        if (req && this.clock >= req.at) {
          if (req.anticipation && !this.slamReq) {
            this.enter("anticipate");
            req.onAnticipationStart?.();
          } else {
            this.beginDecel("normal");
          }
        }
        break;
      }
      case "anticipate": {
        const target = cruise * tn.anticipationSpeedMult;
        this.v += (target - this.v) * Math.min(1, dt / 180);
        const dur = turbo ? tn.turboAnticipationMs : tn.anticipationMs;
        if (this.phaseT >= dur) this.beginDecel("anticipation");
        break;
      }
      case "decel": {
        const d = this.decel!;
        const k = Math.min(1, this.phaseT / d.T);
        const inv = 1 - k;
        this.position = d.from + d.dist * (1 - inv * inv * inv);
        this.v = (3 * d.dist * inv * inv) / (d.T / 1000);
        if (k >= 1) this.enter("settle");
        return;
      }
      case "settle": {
        const d = this.decel!;
        const k = Math.min(1, this.phaseT / d.settleMs);
        this.position = d.land + d.overshoot * (1 - easeInOutSine(k));
        this.v = 0;
        if (k >= 1) this.land();
        return;
      }
    }
    this.position += (this.v * dt) / 1000;
  }

  private enter(phase: Phase) {
    this.phase = phase;
    this.phaseT = 0;
  }

  /**
   * Empieza el frenado hacia el objetivo pedido. La distancia se elige para que la
   * curva cúbica arranque EXACTAMENTE a la velocidad actual (sin saltos) y para que
   * los símbolos objetivo se escriban en la banda fuera de la vista.
   */
  private beginDecel(kind: "normal" | "anticipation" | "slam") {
    const req = this.stopReq;
    if (!req) return;
    const tn = this.tuning();
    const turbo = this.turboActive;
    const cruise = tn.cruise * (turbo ? tn.turboMult : 1);
    let want = turbo ? tn.turboDecelMs : tn.decelMs;
    if (kind === "anticipation") want *= tn.anticipationDecelMult;
    const v0 = Math.max(this.v, cruise * 0.5);
    const base = Math.floor(this.position);
    // Lo visible es k ∈ [base - rows, base + 1]: el objetivo (k = land - r) va más allá.
    const minLand = base + this.rows + 1;
    const ideal = this.position + (v0 * (want / 1000)) / 3;
    const land = Math.max(minLand, Math.ceil(ideal));
    let overshoot = turbo ? tn.turboOvershoot : tn.overshoot;
    if (kind === "anticipation") overshoot *= 1.5;
    if (kind === "slam") overshoot = 0.05;
    const dist = land + overshoot - this.position;
    const T = kind === "slam" ? tn.slamMs : Math.max(80, ((3 * dist) / v0) * 1000);
    for (let r = 0; r < this.rows; r++) this.strip[this.idx(land - r)] = req.target[r];
    this.decel = {
      from: this.position,
      dist,
      T,
      land,
      overshoot,
      settleMs: turbo || kind === "slam" ? tn.turboSettleMs : tn.settleMs,
    };
    this.landing = req;
    this.stopReq = undefined;
    this.dirty = true;
    this.enter("decel");
  }

  private land() {
    const req = this.landing;
    const land = this.decel?.land ?? Math.round(this.position);
    this.position = this.idx(land);
    this.v = 0;
    this.phase = "idle";
    this.phaseT = 0;
    this.decel = undefined;
    this.dirty = true;
    this.render();
    this.bounceImpact();
    req?.resolve();
  }

  /** Coloca el objetivo sin animación (carrete parado). */
  private placeAt(base: number, target: string[]) {
    for (let r = 0; r < this.rows; r++) this.strip[this.idx(base - r)] = target[r];
    this.position = this.idx(base);
    this.dirty = true;
    this.render();
  }

  private bounceImpact() {
    const tn = this.tuning();
    const squashY = this.turboActive ? tn.turboLandSquash : tn.landSquash;
    this.container.setScale(1, squashY);
    this.scene.tweens.add({
      targets: this.container,
      scaleX: 1,
      scaleY: 1,
      duration: 170,
      ease: "Back.easeOut",
    });
  }

  // ------------------------------------------------------------------ //
  // Efectos sobre el carrete
  // ------------------------------------------------------------------ //

  /** Resplandor pulsante sobre el carrete en tensión (anticipación). */
  setAnticipation(on: boolean) {
    if (on) {
      if (!this.anticipationOverlay) {
        const h = this.rows * this.cellH;
        this.anticipationOverlay = this.scene.add
          .image(this.size / 2, h / 2, TEX.glow)
          .setBlendMode(Phaser.BlendModes.ADD)
          .setTint(0xffd23f)
          .setDisplaySize(this.size * 1.5, h * 1.2)
          .setDepth(6);
        this.container.add(this.anticipationOverlay);
      }
      this.anticipationTween?.remove();
      this.anticipationOverlay.setVisible(true).setAlpha(0.25);
      this.anticipationTween = this.scene.tweens.add({
        targets: this.anticipationOverlay,
        alpha: 0.85,
        duration: 220,
        yoyo: true,
        repeat: -1,
        ease: "Sine.easeInOut",
      });
    } else {
      this.anticipationTween?.remove();
      this.anticipationTween = undefined;
      this.anticipationOverlay?.setVisible(false);
    }
  }

  /**
   * Pulso continuo sobre una celda ganadora. Devuelve la función que lo apaga.
   * `color` = color de esa combinación ganadora.
   */
  pulseCell(row: number, color: number = 0xffe066): () => void {
    const cell = this.cells[row + 1];
    if (!cell) return () => {};
    // Círculo limpio aunque la celda no sea cuadrada (móvil 4:5).
    const glowSize = Math.min(this.size, this.cellH) * 1.3;

    if (this.mobile) {
      // Móvil: el símbolo queda quieto; "alumbra" (resplandor que respira) y una
      // estela gira alrededor. Van directo a la escena con depth alto para no quedar
      // detrás de la celda vecina.
      const center = this.cellCenter(row);
      const mobileGlowSize = Math.min(this.size, this.cellH) * 1.0;
      const glow = this.scene.add
        .image(center.x, center.y, TEX.glow)
        .setBlendMode(Phaser.BlendModes.ADD)
        .setTint(color)
        .setDisplaySize(mobileGlowSize, mobileGlowSize)
        .setAlpha(0.4)
        .setDepth(6);
      const glowTween = this.scene.tweens.add({
        targets: glow,
        alpha: 0.2,
        duration: 700,
        yoyo: true,
        repeat: -1,
        ease: "Sine.easeInOut",
      });

      const trail = this.scene.add.graphics().setPosition(center.x, center.y).setDepth(7);
      const trailR = mobileGlowSize * 0.5;
      const arcSpanDeg = 80;
      const segs = 14;
      for (let i = 0; i < segs; i++) {
        const a0 = Phaser.Math.DegToRad((i / segs) * arcSpanDeg);
        const a1 = Phaser.Math.DegToRad(((i + 1) / segs) * arcSpanDeg);
        trail.lineStyle(6, color, 0.85 * (1 - i / segs));
        trail.beginPath();
        trail.arc(0, 0, trailR, a0, a1);
        trail.strokePath();
      }
      trail.setBlendMode(Phaser.BlendModes.ADD);
      // Vuelta irregular (tramos con distinto ritmo), con deltas relativos.
      const trailTween = this.scene.tweens.chain({
        targets: trail,
        loop: -1,
        tweens: [
          { angle: "+=70", duration: 260, ease: "Sine.easeIn" },
          { angle: "+=80", duration: 180, ease: "Sine.easeOut" },
          { angle: "+=80", duration: 300, ease: "Back.easeInOut" },
          { angle: "+=70", duration: 160, ease: "Sine.easeIn" },
          { angle: "+=60", duration: 260, ease: "Sine.easeOut" },
        ],
      });

      return () => {
        glowTween.remove();
        trailTween.destroy(); // TweenChain: destroy() para y limpia toda la cadena
        glow.destroy();
        trail.destroy();
      };
    }

    const glow = this.scene.add
      .image(0, 0, TEX.glow)
      .setBlendMode(Phaser.BlendModes.ADD)
      .setTint(color)
      .setDisplaySize(glowSize, glowSize)
      .setAlpha(0.55);
    cell.container.add(glow);
    const scaleTween = this.scene.tweens.add({
      targets: cell.container,
      scale: 1.12,
      duration: 380,
      yoyo: true,
      repeat: -1,
      ease: "Sine.easeInOut",
    });
    const glowTween = this.scene.tweens.add({
      targets: glow,
      alpha: 0.15,
      duration: 380,
      yoyo: true,
      repeat: -1,
      ease: "Sine.easeInOut",
    });
    return () => {
      scaleTween.remove();
      glowTween.remove();
      cell.container.setScale(1);
      glow.destroy();
    };
  }

  /** Pulso único y sutil (sin glow) para la animación de reposo. */
  idlePulse() {
    const row = Phaser.Math.Between(0, this.rows - 1);
    const cell = this.cells[row + 1];
    if (!cell) return;
    this.scene.tweens.add({
      targets: cell.container,
      scale: 1.08,
      duration: 220,
      yoyo: true,
      ease: "Sine.easeInOut",
    });
  }

  /** Atenúa una celda (símbolos que NO ganaron mientras se muestra un premio). */
  setCellAlpha(row: number, alpha: number) {
    const cell = this.cells[row + 1];
    if (cell) cell.container.setAlpha(alpha);
  }

  /** Contenedor de la celda visible `row` (para animar el símbolo en sí). */
  cellContainer(row: number): Phaser.GameObjects.Container | undefined {
    return this.cells[row + 1]?.container;
  }

  cellCenter(row: number): { x: number; y: number } {
    return {
      x: this.container.x + this.size / 2,
      y: this.container.y + row * this.cellH + this.cellH / 2,
    };
  }

  get column(): number {
    return this.colIndex;
  }
}
