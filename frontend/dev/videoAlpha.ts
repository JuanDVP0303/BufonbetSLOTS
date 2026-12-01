/**
 * F0 de docs/PLAN_VIDEOS.md: ¿mantiene el video su transparencia dentro de Phaser
 * (textura WebGL) y como <video> del DOM? Solo existe en desarrollo (no entra en el build).
 *
 * Paneles de 300×420 en un canvas de 900×420:
 *   A · video de Phaser sobre cuadros pintados en el propio canvas.
 *   B · la misma textura sobre el canvas transparente (cuadros del CSS detrás), como el
 *       juego cuando el fondo es un GIF o video del DOM.
 *   C · <video> del DOM encima del canvas (opción B del plan).
 * En A y B se mide un píxel de la esquina del video (100 % transparente en el clip): si el
 * alfa se pierde, sale el color de relleno del clip en vez de los cuadros.
 */
import Phaser from "phaser";

const W = 900;
const H = 420;
const BOX = 280; // lado del recuadro donde cabe el video, en cada panel
const SAMPLE_INSET = 6; // la muestra se toma a 6 px de la esquina superior izquierda del video
const CLIP_URL = new URL("./clips/alpha_test.webm", import.meta.url).href;
const CONTROL_URL = new URL("./clips/alpha_test_opaque.mp4", import.meta.url).href;

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const verdictEl = $<HTMLPreElement>("verdict");
const domVideo = $<HTMLVideoElement>("domVideo");
const domCounter = $<HTMLDivElement>("domCounter");

function codecReport(): string[] {
  const v = document.createElement("video");
  const ua = navigator.userAgent;
  const hevc = v.canPlayType('video/mp4; codecs="hvc1"');
  const vp9 = v.canPlayType('video/webm; codecs="vp09.00.10.08"');
  // Misma regla que el plan: HEVC con alfa solo en Safari de verdad (Chrome en Mac también dice hvc1).
  const hevcAlpha = hevc !== "" && /Safari/.test(ua) && !/Chrome|Chromium|CriOS|FxiOS|Android/.test(ua);
  return [
    `Navegador: ${ua}`,
    `canPlayType hvc1: "${hevc}" · vp9: "${vp9}"`,
    `Códec elegido con transparencia: ${hevcAlpha ? "HEVC (.mov)" : vp9 ? "WebM VP9" : "ninguno → cinemática por código"}`,
  ];
}

type Rgba = { r: number; g: number; b: number; a: number };
const dist = (p: Rgba, q: Rgba) => Math.hypot(p.r - q.r, p.g - q.g, p.b - q.b);
const fmt = (p: Rgba) => `rgba(${p.r},${p.g},${p.b},${p.a})`;

class AlphaScene extends Phaser.Scene {
  private video?: Phaser.GameObjects.Video;
  private imageB?: Phaser.GameObjects.Image;
  private texts: Phaser.GameObjects.Text[] = [];
  private baseline: { a?: Rgba; b?: Rgba } = {};
  private amount = 0;
  private sourceLabel = "";
  private status: string[] = [];

  constructor() {
    super("alpha");
  }

  create() {
    // Panel A: cuadros morados pintados en el canvas.
    const g = this.add.graphics();
    for (let y = 0; y < H; y += 20) {
      for (let x = 0; x < 300; x += 20) {
        g.fillStyle((x + y) % 40 === 0 ? 0xc46bd6 : 0x6b2f7a, 1).fillRect(x, y, 20, 20);
      }
    }
    // Separadores entre paneles.
    this.add.rectangle(300, H / 2, 2, H, 0xffffff, 0.6);
    this.add.rectangle(600, H / 2, 2, H, 0xffffff, 0.6);
    for (const x of [150, 450]) {
      this.texts.push(
        this.add
          .text(x, H / 2, "", {
            fontFamily: "system-ui, sans-serif", fontSize: "26px", fontStyle: "900", color: "#ffffff",
            align: "center", stroke: "#000000", strokeThickness: 5,
          })
          .setOrigin(0.5)
          .setDepth(10),
      );
    }
    // Color de referencia de cada panel ANTES de que haya video (lo que debe verse a través).
    this.time.delayedCall(100, async () => {
      this.baseline.a = await this.snap(...this.samplePoint(0));
      this.baseline.b = await this.snap(...this.samplePoint(1));
    });
    const renderer = this.game.renderer.type === Phaser.WEBGL ? "WebGL" : "Canvas 2D";
    this.status = [...codecReport(), `Renderer de Phaser: ${renderer}`];
    this.print([]);
  }

  /** Esquina superior izquierda (con margen) del recuadro del video en el panel i. */
  private samplePoint(i: number): [number, number] {
    const v = this.video;
    const w = v ? v.displayWidth : BOX;
    const h = v ? v.displayHeight : BOX;
    return [i * 300 + 150 - w / 2 + SAMPLE_INSET, H / 2 - h / 2 + SAMPLE_INSET];
  }

  play(url: string, label: string) {
    this.video?.destroy();
    this.imageB?.destroy();
    this.imageB = undefined;
    if (this.textures.exists("vid")) this.textures.remove("vid");
    this.sourceLabel = label;
    this.print(["Cargando…"]);

    const video = this.add.video(150, H / 2).setDepth(1);
    this.video = video;
    video.on(Phaser.GameObjects.Events.VIDEO_CREATED, (_v: unknown, w: number, h: number) => {
      const s = Math.min(BOX / w, BOX / h);
      video.setDisplaySize(w * s, h * s);
      video.saveTexture("vid");
      this.imageB = this.add.image(450, H / 2, "vid").setDisplaySize(w * s, h * s).setDepth(1);
      this.time.delayedCall(1200, () => this.measure(w, h));
    });
    video.on(Phaser.GameObjects.Events.VIDEO_ERROR, () =>
      this.print(["✗ Phaser no pudo reproducir el archivo en este navegador (error de video)."]),
    );
    // loadHandler no exige una extensión conocida (Phaser no reconoce .mov como tipo).
    video.loadHandler(url, true);
    video.play(true);

    domVideo.src = url;
    domVideo.play().catch((e) => this.print([`✗ <video> del DOM: ${e}`]));
  }

  /** Phaser atiende UNA captura de píxel por fotograma: hay que pedirlas de una en una. */
  private snap(x: number, y: number): Promise<Rgba> {
    return new Promise((resolve) => {
      this.game.renderer.snapshotPixel(x, y, (c) => {
        const col = c as Phaser.Display.Color;
        resolve({ r: col.red, g: col.green, b: col.blue, a: col.alpha });
      });
    });
  }

  private async measure(w: number, h: number) {
    const lines: string[] = [`Archivo: ${this.sourceLabel} · ${w}×${h}`];
    for (const [panel, i, name] of [
      ["a", 0, "A (Phaser sobre canvas)"],
      ["b", 1, "B (Phaser, canvas transparente)"],
    ] as const) {
      const now = await this.snap(...this.samplePoint(i));
      const base = this.baseline[panel];
      if (!base) {
        lines.push(`? ${name}: sin referencia`);
        continue;
      }
      // En B el canvas es transparente: lo correcto es que el píxel siga con alfa ~0.
      const ok = panel === "b" ? now.a < 12 : dist(now, base) < 30;
      lines.push(`${ok ? "✓ ALFA OK     " : "✗ ALFA PERDIDO"} ${name}: antes ${fmt(base)} → con video ${fmt(now)}`);
    }
    this.print([...lines, "C (<video> del DOM): comprobar a simple vista."]);
  }

  private print(extra: string[]) {
    verdictEl.innerHTML = [...this.status, "", ...extra]
      .map((l) => {
        const cls = l.startsWith("✓") ? "ok" : l.startsWith("✗") ? "bad" : l.startsWith("?") ? "warn" : "";
        const safe = l.replace(/[&<>]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[ch]!);
        return cls ? `<span class="${cls}">${safe}</span>` : safe;
      })
      .join("\n");
  }

  update(_t: number, dt: number) {
    if (!this.video) return;
    this.amount = (this.amount + dt * 3.7) % 100000;
    const label = `BIG WIN\n${(this.amount / 100).toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    for (const t of this.texts) t.setText(label);
    domCounter.innerText = label;
  }
}

const game = new Phaser.Game({
  type: Phaser.AUTO,
  parent: "stage",
  width: W,
  height: H,
  transparent: true,
  scale: { mode: Phaser.Scale.NONE },
  scene: AlphaScene,
});

const scene = () => game.scene.getScene("alpha") as AlphaScene;
$<HTMLButtonElement>("play").addEventListener("click", () => scene().play(CLIP_URL, "alpha_test.webm"));
$<HTMLButtonElement>("control").addEventListener("click", () =>
  scene().play(CONTROL_URL, "alpha_test_opaque.mp4 (control sin alfa)"),
);
$<HTMLInputElement>("file").addEventListener("change", (ev) => {
  const file = (ev.target as HTMLInputElement).files?.[0];
  if (file) scene().play(URL.createObjectURL(file), `${file.name} (${(file.size / 1024).toFixed(0)} KB)`);
});
