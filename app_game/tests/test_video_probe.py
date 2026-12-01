"""Lectura de cabeceras de video sin ffprobe (app_game/uploads.py), con clips reales
generados por ffmpeg (app_game/tests/clips/)."""
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from app_game.uploads import UploadRejected, probe_video

MEDIA = Path(__file__).parent / "clips"


def clip(name, content=None):
    return SimpleUploadedFile(name, content if content is not None else (MEDIA / name).read_bytes())


def test_webm_with_alpha():
    info = probe_video(clip("vp9_alpha.webm"))
    assert (info.container, info.codec, info.alpha) == ("webm", "vp9", True)
    assert (info.width, info.height, info.duration_ms) == (64, 64, 500)


def test_webm_without_alpha():
    info = probe_video(clip("vp9_opaque.webm"))
    assert (info.codec, info.alpha) == ("vp9", False)


def test_mp4_with_index_at_the_end():
    """ffmpeg sin +faststart deja `moov` detrás de `mdat`."""
    info = probe_video(clip("h264_landscape.mp4"))
    assert (info.container, info.codec, info.width, info.height, info.duration_ms) == ("mp4", "avc1", 96, 54, 500)


def test_mp4_faststart_portrait():
    info = probe_video(clip("h264_portrait_faststart.mp4"))
    assert (info.codec, info.width, info.height) == ("avc1", 54, 96)


@pytest.mark.parametrize("name", ["vp9_alpha.webm", "h264_portrait_faststart.mp4", "h264_landscape.mp4"])
def test_truncated_file_is_rejected(name):
    data = (MEDIA / name).read_bytes()
    with pytest.raises(UploadRejected):
        probe_video(clip(name, data[:40]))


def test_unknown_signature_is_rejected():
    with pytest.raises(UploadRejected):
        probe_video(clip("x.mp4", b"GIF89a" + b"\0" * 64))
