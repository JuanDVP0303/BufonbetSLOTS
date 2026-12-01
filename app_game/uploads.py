"""
Validación de los archivos que sube el master (assets del tema y videos de cinemáticas).

/media/ se sirve desde el MISMO dominio que el juego: un archivo con HTML dentro publicado
como `x.html` sería una página de ese dominio (XSS almacenado). Por eso:
  - el tipo se decide por el CONTENIDO (firma y cabeceras), nunca por el nombre ni por el
    Content-Type que manda el navegador;
  - la extensión del nombre tiene que ser de la familia esperada;
  - el archivo se guarda con un nombre generado aquí y la extensión del tipo REAL
    (`stored_name`), así que el nombre original nunca llega al disco;
  - hay un tamaño máximo por tipo.

El servidor no tiene ffprobe: de los contenedores de video (WebM y MP4/MOV) se leen a mano
solo los elementos de cabecera necesarios (códec, alfa, dimensiones y duración).
"""
import struct
import uuid
import warnings
from dataclasses import dataclass
from pathlib import PurePath

from PIL import Image

MB = 1024 * 1024
MAX_IMAGE_BYTES = 12 * MB
MAX_AUDIO_BYTES = 12 * MB
MAX_BACKGROUND_VIDEO_BYTES = 10 * MB
# Límites de los clips de cinemáticas (el diseñador tiene 2 y 6 MB; esto deja margen).
MAX_VIDEO_LONG_SIDE = 1920
MAX_VIDEO_SHORT_SIDE = 1080
MAX_VIDEO_SECONDS = 30
# Cuánto se lee como mucho para encontrar las pistas de un WebM (van antes de los datos)
# y el índice `moov` de un MP4/MOV (puede ir al final, pero ocupa poco).
WEBM_HEADER_BYTES = 2 * MB
MAX_MOOV_BYTES = 4 * MB


class UploadRejected(ValueError):
    """El archivo no se acepta. El mensaje se muestra tal cual al master."""


def _ext(name):
    return PurePath(name or "").suffix.lower().lstrip(".")


def _check_size(file, max_bytes, what):
    if file.size > max_bytes:
        raise UploadRejected(
            f"{what} pesa {file.size / MB:.1f} MB; el máximo es {max_bytes // MB} MB."
        )


def _head(file, n):
    file.seek(0)
    data = file.read(n)
    file.seek(0)
    return data


def stored_name(*parts, ext):
    """Nombre en disco generado por el servidor: `<partes>-<aleatorio>.<ext>`."""
    safe = "-".join(str(p) for p in parts if p)
    return f"{safe}-{uuid.uuid4().hex[:10]}.{ext}"


# --------------------------------------------------------------------------- #
# Imágenes                                                                     #
# --------------------------------------------------------------------------- #
IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
_PIL_FORMATS = {"PNG": "png", "JPEG": "jpg", "GIF": "gif", "WEBP": "webp"}


def check_image(file, *, max_bytes=MAX_IMAGE_BYTES):
    """PNG, JPG, GIF o WEBP de verdad (SVG no: puede llevar scripts). Devuelve la extensión."""
    _check_size(file, max_bytes, "La imagen")
    if _ext(file.name) not in IMAGE_EXTENSIONS:
        raise UploadRejected("Formato de imagen no permitido: usa PNG, JPG, GIF o WEBP.")
    try:
        with warnings.catch_warnings():
            # Una imagen descomunal (bomba de descompresión) se rechaza, no solo se avisa.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            file.seek(0)
            with Image.open(file) as img:
                fmt = img.format
                img.verify()
    except Exception:
        raise UploadRejected("El archivo no es una imagen válida (PNG, JPG, GIF o WEBP).") from None
    finally:
        file.seek(0)
    if fmt not in _PIL_FORMATS:
        raise UploadRejected("Formato de imagen no permitido: usa PNG, JPG, GIF o WEBP.")
    return _PIL_FORMATS[fmt]


# --------------------------------------------------------------------------- #
# Audio                                                                        #
# --------------------------------------------------------------------------- #
_AUDIO_FAMILIES = {"mp3": {"mp3"}, "ogg": {"ogg", "oga", "opus"}, "m4a": {"m4a", "mp4", "aac"}, "wav": {"wav"}}
AUDIO_EXTENSIONS = set().union(*_AUDIO_FAMILIES.values())


def check_audio(file, *, max_bytes=MAX_AUDIO_BYTES):
    """MP3, OGG, M4A o WAV, por su firma. Devuelve la extensión."""
    _check_size(file, max_bytes, "El audio")
    if _ext(file.name) not in AUDIO_EXTENSIONS:
        raise UploadRejected("Formato de audio no permitido: usa MP3, OGG, M4A o WAV.")
    head = _head(file, 12)
    # Sincronía de trama MPEG (11 bits a 1) con capa distinta de 00 (00 sería AAC/ADTS).
    mpeg_frame = len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0 and (head[1] & 0x06)
    if head[:3] == b"ID3" or mpeg_frame:
        kind = "mp3"
    elif head[:4] == b"OggS":
        kind = "ogg"
    elif head[4:8] == b"ftyp":
        kind = "m4a"
    elif head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        kind = "wav"
    else:
        raise UploadRejected("El archivo no es un audio válido (MP3, OGG, M4A o WAV).")
    if _ext(file.name) not in _AUDIO_FAMILIES[kind]:
        raise UploadRejected(f"El contenido es {kind.upper()} pero el nombre dice .{_ext(file.name)}.")
    return kind


# --------------------------------------------------------------------------- #
# Video: lectura de cabeceras                                                  #
# --------------------------------------------------------------------------- #
@dataclass
class VideoInfo:
    container: str  # "webm" | "mp4" | "mov"
    codec: str  # WebM: "vp8" | "vp9" | "av1"; MP4/MOV: la entrada de muestra ("avc1", "hvc1", …)
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    # WebM: AlphaMode de la pista. MP4/MOV: None (el alfa de HEVC no se ve sin decodificar).
    alpha: bool | None = None


_BAD_VIDEO = "El archivo no es un video válido (WebM o MP4/MOV)."

# -- WebM (EBML) ------------------------------------------------------------- #
_EBML, _DOCTYPE = 0x1A45DFA3, 0x4282
_SEGMENT, _INFO, _TIMECODE_SCALE, _DURATION = 0x18538067, 0x1549A966, 0x2AD7B1, 0x4489
_TRACKS, _TRACK_ENTRY, _TRACK_TYPE, _CODEC_ID = 0x1654AE6B, 0xAE, 0x83, 0x86
_VIDEO, _PIXEL_W, _PIXEL_H, _ALPHA_MODE = 0xE0, 0xB0, 0xBA, 0x53C0
_CLUSTER = 0x1F43B675
_WEBM_CODECS = {"V_VP8": "vp8", "V_VP9": "vp9", "V_AV1": "av1"}


def _vint(buf, pos, *, keep_marker):
    """Entero de longitud variable de EBML. Devuelve (valor, bytes, ¿tamaño desconocido?)."""
    if pos >= len(buf) or buf[pos] == 0:
        raise UploadRejected(_BAD_VIDEO)
    first = buf[pos]
    length = 9 - first.bit_length()
    if pos + length > len(buf):
        raise UploadRejected(_BAD_VIDEO)
    value = first if keep_marker else first & ((1 << (8 - length)) - 1)
    for b in buf[pos + 1 : pos + length]:
        value = (value << 8) | b
    unknown = not keep_marker and value == (1 << (7 * length)) - 1
    return value, length, unknown


def _ebml_children(buf, start, end):
    """(id, inicio, fin) de los elementos hijos en buf[start:end], recortados al búfer."""
    pos = start
    while pos < end:
        eid, n, _ = _vint(buf, pos, keep_marker=True)
        size, m, unknown = _vint(buf, pos + n, keep_marker=False)
        data = pos + n + m
        data_end = end if unknown else data + size
        yield eid, data, min(data_end, end)
        if unknown:
            return
        pos = data_end


def _uint(b):
    return int.from_bytes(b, "big")


def _probe_webm(file):
    buf = _head(file, WEBM_HEADER_BYTES)
    doctype = None
    info = VideoInfo(container="webm", codec="")
    for eid, s, e in _ebml_children(buf, 0, len(buf)):
        if eid == _EBML:
            for cid, cs, ce in _ebml_children(buf, s, e):
                if cid == _DOCTYPE:
                    doctype = buf[cs:ce].rstrip(b"\0").decode("ascii", "replace")
        elif eid == _SEGMENT:
            scale, duration = 1_000_000, None
            for cid, cs, ce in _ebml_children(buf, s, e):
                if cid == _INFO:
                    for iid, i_s, i_e in _ebml_children(buf, cs, ce):
                        if iid == _TIMECODE_SCALE:
                            scale = _uint(buf[i_s:i_e])
                        elif iid == _DURATION and i_e - i_s in (4, 8):
                            duration = struct.unpack(">f" if i_e - i_s == 4 else ">d", buf[i_s:i_e])[0]
                elif cid == _TRACKS:
                    for tid, ts, te in _ebml_children(buf, cs, ce):
                        if tid == _TRACK_ENTRY and not info.codec:
                            _read_webm_track(buf, ts, te, info)
                elif cid == _CLUSTER:
                    break  # empiezan los datos: las pistas ya tendrían que haber salido
            if duration is not None:
                info.duration_ms = round(duration * scale / 1_000_000)
            break
    if doctype != "webm":
        raise UploadRejected("El archivo no es un WebM.")
    if not info.codec:
        raise UploadRejected("El WebM no tiene una pista de video VP8, VP9 o AV1.")
    return info


def _read_webm_track(buf, start, end, info):
    track_type, codec_id, video = None, None, None
    for eid, s, e in _ebml_children(buf, start, end):
        if eid == _TRACK_TYPE:
            track_type = _uint(buf[s:e])
        elif eid == _CODEC_ID:
            codec_id = buf[s:e].rstrip(b"\0").decode("ascii", "replace")
        elif eid == _VIDEO:
            video = (s, e)
    if track_type != 1 or codec_id not in _WEBM_CODECS:
        return
    info.codec = _WEBM_CODECS[codec_id]
    info.alpha = False
    if video:
        for eid, s, e in _ebml_children(buf, *video):
            if eid == _PIXEL_W:
                info.width = _uint(buf[s:e])
            elif eid == _PIXEL_H:
                info.height = _uint(buf[s:e])
            elif eid == _ALPHA_MODE:
                info.alpha = _uint(buf[s:e]) == 1


# -- MP4 / MOV (ISO BMFF) ---------------------------------------------------- #
def _box_header(head, pos, end):
    """(tipo, inicio de los datos, fin de la caja) leyendo la cabecera en `head`."""
    if len(head) < 8:
        raise UploadRejected(_BAD_VIDEO)
    size, typ, hdr = _uint(head[0:4]), head[4:8], 8
    if size == 1:
        if len(head) < 16:
            raise UploadRejected(_BAD_VIDEO)
        size, hdr = _uint(head[8:16]), 16
    elif size == 0:
        size = end - pos
    if size < hdr:
        raise UploadRejected(_BAD_VIDEO)
    return typ, pos + hdr, pos + size


def _boxes(buf, start, end):
    pos = start
    while pos + 8 <= end:
        typ, s, e = _box_header(buf[pos : pos + 16], pos, end)
        yield typ, s, min(e, end)
        pos = e


def _file_boxes(file):
    """Cajas de primer nivel sin leer `mdat` (puede ocupar casi todo el archivo)."""
    total = file.size
    pos = 0
    while pos + 8 <= total:
        file.seek(pos)
        typ, s, e = _box_header(file.read(16), pos, total)
        yield typ, s, min(e, total)
        pos = e


def _child(buf, start, end, path):
    """Primera caja que sigue la ruta de tipos `path` dentro de buf[start:end]."""
    for typ, s, e in _boxes(buf, start, end):
        if typ == path[0]:
            return (s, e) if len(path) == 1 else _child(buf, s, e, path[1:])
    return None


def _probe_isobmff(file):
    ftyp = moov = None
    for typ, s, e in _file_boxes(file):
        if typ == b"ftyp" and ftyp is None:
            file.seek(s)
            ftyp = file.read(min(e - s, 256))
        elif typ == b"moov":
            if e - s > MAX_MOOV_BYTES:
                raise UploadRejected(_BAD_VIDEO)
            file.seek(s)
            moov = file.read(e - s)
            break
    file.seek(0)
    if not ftyp or len(ftyp) < 4:
        raise UploadRejected(_BAD_VIDEO)
    if moov is None:
        raise UploadRejected("El MP4/MOV no tiene índice (caja moov): vuelve a exportarlo.")
    info = VideoInfo(container="mov" if ftyp[:4] == b"qt  " else "mp4", codec="")

    mvhd = _child(moov, 0, len(moov), [b"mvhd"])
    if mvhd:
        s = mvhd[0]
        if moov[s] == 1:
            timescale, duration = _uint(moov[s + 20 : s + 24]), _uint(moov[s + 24 : s + 32])
        else:
            timescale, duration = _uint(moov[s + 12 : s + 16]), _uint(moov[s + 16 : s + 20])
        if timescale and duration:
            info.duration_ms = round(duration * 1000 / timescale)

    for typ, s, e in _boxes(moov, 0, len(moov)):
        if typ != b"trak":
            continue
        hdlr = _child(moov, s, e, [b"mdia", b"hdlr"])
        if not hdlr or moov[hdlr[0] + 8 : hdlr[0] + 12] != b"vide":
            continue
        stsd = _child(moov, s, e, [b"mdia", b"minf", b"stbl", b"stsd"])
        if not stsd or stsd[1] - stsd[0] < 8 + 36:
            continue
        entry = stsd[0] + 8  # versión/flags (4) + nº de entradas (4)
        info.codec = moov[entry + 4 : entry + 8].decode("ascii", "replace")
        info.width = _uint(moov[entry + 32 : entry + 34])
        info.height = _uint(moov[entry + 34 : entry + 36])
        break
    if not info.codec:
        raise UploadRejected("El MP4/MOV no tiene pista de video.")
    return info


def probe_video(file):
    """Lee el contenedor por su firma: WebM (1A 45 DF A3) o MP4/MOV (`ftyp` en el byte 4)."""
    head = _head(file, 12)
    try:
        if head[:4] == bytes.fromhex("1A45DFA3"):
            return _probe_webm(file)
        if head[4:8] == b"ftyp":
            return _probe_isobmff(file)
    except UploadRejected:
        raise
    except (IndexError, ValueError, struct.error):  # cabecera truncada o corrupta
        raise UploadRejected(_BAD_VIDEO) from None
    finally:
        file.seek(0)
    raise UploadRejected(_BAD_VIDEO)


# --------------------------------------------------------------------------- #
# Video: reglas                                                                #
# --------------------------------------------------------------------------- #
def check_background_video(file, *, max_bytes=MAX_BACKGROUND_VIDEO_BYTES):
    """Fondo del juego: WebM (VP8/VP9/AV1) o MP4 (H.264, HEVC o AV1). Devuelve la extensión."""
    _check_size(file, max_bytes, "El video")
    if _ext(file.name) not in {"webm", "mp4", "m4v"}:
        raise UploadRejected("Formato de video no permitido: usa WebM o MP4.")
    info = probe_video(file)
    if info.container == "webm":
        return "webm"
    if info.container == "mp4" and info.codec in {"avc1", "avc3", "hvc1", "hev1", "av01"}:
        return "mp4"
    raise UploadRejected("Formato de video no permitido: usa WebM o MP4 (H.264).")


# Códec de cinemática (VideoCodec) -> (extensiones aceptadas, extensión guardada).
_CINEMATIC_EXTENSIONS = {"webm": ({"webm"}, "webm"), "hevc": ({"mov", "mp4"}, "mov"), "mp4": ({"mp4", "m4v"}, "mp4")}


def check_cinematic_video(file, *, codec, transparent, orientation, max_bytes):
    """
    Clip de una cinemática (`GameVideo`). `codec` es lo que el master dice subir:
      - "webm": WebM VP9; si el momento es transparente, con canal alfa.
      - "hevc": MOV/MP4 con entrada `hvc1` (Safari no reproduce `hev1`).
      - "mp4":  MP4 H.264.
    Devuelve (VideoInfo, extensión con la que se guarda).
    """
    _check_size(file, max_bytes, "El video")
    accepted, stored_ext = _CINEMATIC_EXTENSIONS[codec]
    if _ext(file.name) not in accepted:
        raise UploadRejected(f"Para {codec.upper()} el archivo tiene que ser .{' o .'.join(sorted(accepted))}.")
    info = probe_video(file)
    if codec == "webm":
        if info.container != "webm" or info.codec != "vp9":
            raise UploadRejected("El WebM tiene que ser VP9.")
        if transparent and not info.alpha:
            raise UploadRejected("El WebM no tiene canal alfa: este momento necesita transparencia.")
    elif codec == "hevc":
        if info.codec == "hev1":
            raise UploadRejected("El HEVC está marcado como hev1 y Safari solo reproduce hvc1: vuelve a exportarlo.")
        if info.container == "webm" or info.codec != "hvc1":
            raise UploadRejected("El archivo no es HEVC (hvc1).")
    elif info.container != "mp4" or info.codec not in {"avc1", "avc3"}:
        raise UploadRejected("El MP4 tiene que ser H.264.")

    if info.width and info.height:
        long_side, short_side = max(info.width, info.height), min(info.width, info.height)
        if long_side > MAX_VIDEO_LONG_SIDE or short_side > MAX_VIDEO_SHORT_SIDE:
            raise UploadRejected(
                f"El video mide {info.width}×{info.height}; el máximo es "
                f"{MAX_VIDEO_LONG_SIDE}×{MAX_VIDEO_SHORT_SIDE} (o {MAX_VIDEO_SHORT_SIDE}×{MAX_VIDEO_LONG_SIDE})."
            )
        if orientation == "landscape" and info.width < info.height:
            raise UploadRejected(f"Se esperaba un video horizontal y mide {info.width}×{info.height}.")
        if orientation == "portrait" and info.width > info.height:
            raise UploadRejected(f"Se esperaba un video vertical y mide {info.width}×{info.height}.")
    if info.duration_ms and info.duration_ms > MAX_VIDEO_SECONDS * 1000:
        raise UploadRejected(f"El video dura {info.duration_ms / 1000:.1f} s; el máximo es {MAX_VIDEO_SECONDS} s.")
    return info, stored_ext
