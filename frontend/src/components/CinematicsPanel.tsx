// Sección "Cinemáticas (video)" de la ficha de un casino (docs/PLAN_VIDEOS.md, F2).
// Los videos son OPCIONALES: si falta alguno (o no carga a tiempo), el juego usa la
// animación por código. Las reglas de cada momento (partes, códecs, orientaciones y
// peso) vienen del backend para no duplicarlas aquí.
import { useCallback, useEffect, useRef, useState } from "react";
import {
  GameVideoRow,
  GameVideosResponse,
  VideoCodec,
  VideoMomentSpec,
  VideoOrientation,
  VideoPart,
  deleteGameVideo,
  listGameVideos,
  uploadGameVideo,
} from "../api/master";

type Notify = (t: string, k?: "error" | "ok") => void;
type Slot = { moment: string; part: VideoPart; codec: VideoCodec; orientation: VideoOrientation };

const PART_LABEL: Record<VideoPart, string> = { intro: "Entrada", loop: "Bucle", outro: "Salida" };
const PART_WITH_ARTICLE: Record<VideoPart, string> = { intro: "la entrada", loop: "el bucle", outro: "la salida" };
const CODEC_LABEL: Record<VideoCodec, string> = { webm: "WebM", hevc: "HEVC", mp4: "MP4" };
const CODEC_HINT: Record<VideoCodec, string> = { webm: "Chrome · Android", hevc: "Safari · iPhone", mp4: "todos" };
const ORIENT_LABEL: Record<VideoOrientation, string> = {
  landscape: "Horizontal",
  portrait: "Vertical",
  any: "Ambas (se recorta)",
};
const ORIENT_ORDER: VideoOrientation[] = ["landscape", "portrait", "any"];
const ACCEPT: Record<VideoCodec, string> = {
  webm: ".webm,video/webm",
  hevc: ".mov,.mp4,video/quicktime,video/mp4",
  mp4: ".mp4,video/mp4",
};

const MB = 1024 * 1024;
const fmtMb = (n: number) => (n < MB ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / MB).toFixed(1)} MB`);
const slotKey = (s: Slot) => `${s.moment}/${s.part}/${s.orientation}/${s.codec}`;

/** Avisos de un momento con algún video subido. Sin videos no hay aviso: se usa el código. */
export function momentWarnings(spec: VideoMomentSpec, videos: GameVideoRow[]): string[] {
  const out: string[] = [];
  for (const part of spec.parts) {
    const files = videos.filter((v) => v.part === part);
    if (!files.length) {
      if (!spec.optional_parts.includes(part)) {
        out.push(`Falta ${PART_WITH_ARTICLE[part]}: hasta que esté, se usará la animación por código.`);
      }
      continue;
    }
    if (spec.transparent) {
      if (!files.some((v) => v.codec === "hevc")) {
        out.push(`${PART_LABEL[part]}: falta la versión HEVC; en iPhone y Safari se usará la animación por código.`);
      }
      if (!files.some((v) => v.codec === "webm")) {
        out.push(`${PART_LABEL[part]}: falta la versión WebM; en Chrome y Android se usará la animación por código.`);
      }
    }
    if (spec.orientations.length > 1) {
      const have = new Set(files.map((v) => v.orientation));
      if (!have.has("any")) {
        if (!have.has("portrait")) {
          out.push(`${PART_LABEL[part]}: falta la versión vertical; en móvil se usará la animación por código.`);
        }
        if (!have.has("landscape")) {
          out.push(`${PART_LABEL[part]}: falta la versión horizontal; en escritorio se usará la animación por código.`);
        }
      }
    }
  }
  return out;
}

function VideoSlot({
  slot, spec, video, progress, onUpload, onDelete,
}: {
  slot: Slot;
  spec: VideoMomentSpec;
  video?: GameVideoRow;
  progress?: number;
  onUpload: (file: File) => void;
  onDelete: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const [previewFailed, setPreviewFailed] = useState(false);
  const ref = useRef<HTMLVideoElement>(null);
  useEffect(() => setPreviewFailed(false), [video?.url]);
  const uploading = progress !== undefined;

  return (
    <div className={`cine-slot${video ? " has" : ""}`}>
      <div className="cine-slot-title">
        <b>{PART_LABEL[slot.part]}</b>
        {spec.optional_parts.includes(slot.part) && <i> (opcional)</i>} · {CODEC_LABEL[slot.codec]}
        <small>{CODEC_HINT[slot.codec]}</small>
      </div>
      <div
        className={`cine-preview${spec.transparent ? " checker" : ""}`}
        onMouseEnter={() => ref.current?.play().catch(() => undefined)}
        onMouseLeave={() => ref.current?.pause()}
      >
        {video && !previewFailed && (
          <video
            key={video.url}
            ref={ref}
            src={`${video.url}#t=0.1`}
            muted
            loop
            playsInline
            preload="metadata"
            onError={() => setPreviewFailed(true)}
          />
        )}
        {video && previewFailed && (
          <span className="cine-note">
            Vista previa no disponible en este navegador{slot.codec === "hevc" ? " (ábrelo en Safari)" : ""}
          </span>
        )}
        {!video && !uploading && <span className="cine-note">Sin archivo</span>}
        {uploading && (
          <div className="cine-progress" role="progressbar" aria-valuenow={Math.round(progress * 100)}>
            <div style={{ width: `${progress * 100}%` }} />
            <span>{Math.round(progress * 100)} %</span>
          </div>
        )}
      </div>
      {video && (
        <div className="cine-meta">
          {fmtMb(video.size_bytes)}
          {video.duration_ms != null && ` · ${(video.duration_ms / 1000).toFixed(1)} s`}
          {video.width && video.height ? ` · ${video.width}×${video.height}` : ""}
        </div>
      )}
      <div className="cine-actions">
        <label className={`btn ghost btn-small${uploading ? " disabled" : ""}`}>
          {video ? "Reemplazar" : "Subir"}
          <input
            type="file"
            accept={ACCEPT[slot.codec]}
            disabled={uploading}
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) onUpload(f);
            }}
          />
        </label>
        {video && !confirming && (
          <button type="button" className="link danger" onClick={() => setConfirming(true)}>
            Borrar
          </button>
        )}
        {video && confirming && (
          <span className="cine-confirm">
            ¿Borrar?{" "}
            <button type="button" className="link danger" onClick={() => { setConfirming(false); onDelete(); }}>
              Sí
            </button>{" "}
            <button type="button" className="link" onClick={() => setConfirming(false)}>
              No
            </button>
          </span>
        )}
      </div>
    </div>
  );
}

export function CinematicsPanel({ token, slug, notify }: { token: string; slug: string; notify: Notify }) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<GameVideosResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [progress, setProgress] = useState<Record<string, number>>({});

  const load = useCallback(async () => {
    try {
      setData(await listGameVideos(token, slug));
      setLoadError(null);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "Error al cargar los videos");
    }
  }, [token, slug]);

  useEffect(() => {
    if (open && !data) load();
  }, [open, data, load]);

  async function upload(slot: Slot, spec: VideoMomentSpec, file: File) {
    if (file.size > spec.max_bytes) {
      notify(`${file.name} pesa ${fmtMb(file.size)}; el máximo para este momento es ${fmtMb(spec.max_bytes)}.`);
      return;
    }
    const key = slotKey(slot);
    setProgress((p) => ({ ...p, [key]: 0 }));
    try {
      await uploadGameVideo(token, slug, slot, file, (f) => setProgress((p) => ({ ...p, [key]: f })));
      await load();
      notify(`Subido: ${spec.label} · ${PART_LABEL[slot.part].toLowerCase()} (${CODEC_LABEL[slot.codec]}).`, "ok");
    } catch (e) {
      notify(e instanceof Error ? e.message : "Error al subir el video");
    } finally {
      setProgress((p) => {
        const c = { ...p };
        delete c[key];
        return c;
      });
    }
  }

  async function remove(video: GameVideoRow) {
    try {
      await deleteGameVideo(token, slug, video.id);
      await load();
    } catch (e) {
      notify(e instanceof Error ? e.message : "Error al borrar el video");
    }
  }

  return (
    <div className="cine-panel">
      <div className="cine-panel-head">
        <h4 className="muted">Cinemáticas (video)</h4>
        <button type="button" className="btn ghost btn-small" onClick={() => setOpen((o) => !o)}>
          {open ? "Ocultar" : "Mostrar"}
        </button>
      </div>
      {open && (
        <>
          <p className="muted cine-intro">
            Opcionales. Si un momento no tiene video, o no carga a tiempo, el juego usa la animación por
            código. Con transparencia hacen falta dos archivos por parte: WebM (Chrome, Android) y HEVC
            (Safari, iPhone).
          </p>
          {loadError && <p className="error">{loadError}</p>}
          {!data && !loadError && <p className="muted">Cargando…</p>}
          {data &&
            Object.entries(data.moments).map(([moment, spec]) => {
              const mine = data.videos.filter((v) => v.moment === moment);
              const warnings = mine.length ? momentWarnings(spec, mine) : [];
              const state = !mine.length ? "none" : warnings.length ? "partial" : "complete";
              const orientations = ORIENT_ORDER.filter((o) => spec.orientations.includes(o));
              return (
                <div className="cine-moment" key={moment}>
                  <div className="cine-moment-head">
                    <b>{spec.label}</b>
                    <span className="muted">
                      {spec.transparent ? "con transparencia" : "pantalla completa"} · máx. {fmtMb(spec.max_bytes)} por archivo
                    </span>
                    <span className={`cine-state ${state}`}>
                      {state === "none" ? "Animación por código" : state === "complete" ? "Video completo" : "Video incompleto"}
                    </span>
                  </div>
                  {warnings.length > 0 && (
                    <ul className="cine-warnings">
                      {warnings.map((w) => <li key={w}>{w}</li>)}
                    </ul>
                  )}
                  {orientations.map((orientation) => (
                    <div className="cine-row" key={orientation}>
                      {orientations.length > 1 && <div className="cine-row-label">{ORIENT_LABEL[orientation]}</div>}
                      {/* Una columna por parte; dentro, un hueco por códec. */}
                      <div className="cine-slots" style={{ ["--cine-cols" as string]: spec.parts.length }}>
                        {spec.parts.map((part) => (
                          <div className="cine-part" key={part}>
                            {spec.codecs.map((codec) => {
                              const slot: Slot = { moment, part, codec, orientation };
                              const video = mine.find(
                                (v) => v.part === part && v.codec === codec && v.orientation === orientation,
                              );
                              return (
                                <VideoSlot
                                  key={slotKey(slot)}
                                  slot={slot}
                                  spec={spec}
                                  video={video}
                                  progress={progress[slotKey(slot)]}
                                  onUpload={(f) => upload(slot, spec, f)}
                                  onDelete={() => video && remove(video)}
                                />
                              );
                            })}
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              );
            })}
        </>
      )}
    </div>
  );
}
