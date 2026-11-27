import Phaser from "phaser";

/** Sufijo de la textura desenfocada de un símbolo: `sym-X` → `sym-X~blur`. */
export const BLUR_SUFFIX = "~blur";

/**
 * Hornea UNA VEZ una versión con desenfoque de movimiento VERTICAL de `srcKey` (el
 * símbolo que se ve girando). Sin shaders ni preFX por sprite: en el giro el carrete
 * solo cambia de textura, así que cuesta lo mismo que una imagen normal.
 *
 * `customData.bakeScale` = px horneados por px del asset ORIGINAL (igual que las
 * texturas horneadas de escritorio), para que el carrete la dibuje al mismo tamaño.
 * Devuelve false si no se pudo (p. ej. canvas "tainted" por CORS): el carrete sigue
 * con la textura nítida.
 */
export function bakeMotionBlur(scene: Phaser.Scene, srcKey: string, maxSide = 320): boolean {
  const dstKey = srcKey + BLUR_SUFFIX;
  if (scene.textures.exists(dstKey)) return true;
  if (!scene.textures.exists(srcKey)) return false;
  try {
    const tex = scene.textures.get(srcKey);
    const src = tex.getSourceImage() as CanvasImageSource & { width: number; height: number };
    const srcBake = (tex as unknown as { customData?: { bakeScale?: number } }).customData?.bakeScale ?? 1;
    const scale = Math.min(1, maxSide / Math.max(src.width, src.height));
    const w = Math.max(1, Math.round(src.width * scale));
    const h = Math.max(1, Math.round(src.height * scale));
    // Estela hacia arriba y abajo: ±18 % del alto, con margen para no recortarla.
    const reach = h * 0.18;
    const pad = Math.ceil(reach + 2);
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h + pad * 2;
    const ctx = canvas.getContext("2d")!;

    // Media móvil de N copias desplazadas (de fuera hacia dentro): con alfa 1/(i+1)
    // cada copia pesa lo mismo que las anteriores, así que el resultado es un
    // promedio y no un "fantasma" de bordes duros.
    const taps = 13;
    const offsets: number[] = [];
    for (let i = 0; i < taps; i++) offsets.push(-reach + (2 * reach * i) / (taps - 1));
    offsets.sort((a, b) => Math.abs(b) - Math.abs(a));
    offsets.forEach((dy, i) => {
      ctx.globalAlpha = 1 / (i + 1);
      ctx.drawImage(src, 0, pad + dy, w, h);
    });
    // Un poco de definición en el centro: el símbolo se sigue reconociendo al girar.
    ctx.globalAlpha = 0.22;
    ctx.drawImage(src, 0, pad, w, h);
    ctx.globalAlpha = 1;
    ctx.getImageData(0, 0, 1, 1); // fuerza el chequeo de CORS antes de subirla a la GPU

    const blurTex = scene.textures.addCanvas(dstKey, canvas);
    if (!blurTex) return false;
    (blurTex as unknown as { customData: Record<string, unknown> }).customData.bakeScale = srcBake * scale;
    return true;
  } catch {
    if (scene.textures.exists(dstKey)) scene.textures.remove(dstKey);
    return false;
  }
}
