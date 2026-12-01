"""API del master para los videos de cinemáticas (docs/PLAN_VIDEOS.md, F1):
GET/POST /api/v1/master/games/<slug>/videos/ y DELETE .../videos/<id>/."""
import struct
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from app_game.models import GameVideo
from app_game.tests.factories import make_fs_game

pytestmark = pytest.mark.django_db

CLIPS = Path(__file__).parent / "clips"
HTML = b"<!doctype html><script>alert(1)</script>"


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


@pytest.fixture
def master_client():
    master = get_user_model().objects.create_superuser("master@test.local", "master@test.local", "x")
    client = APIClient()
    client.force_authenticate(user=master)
    return client


# -- MOV/MP4 sintético: la cabecera mínima que lee app_game/uploads.py ------- #
def _box(typ, payload=b""):
    return struct.pack(">I", 8 + len(payload)) + typ + payload


def _full(typ, payload):
    return _box(typ, b"\0\0\0\0" + payload)  # versión 0 + flags


def synthetic_mov(codec=b"hvc1", w=1080, h=1080, brand=b"qt  ", seconds=2):
    ftyp = _box(b"ftyp", brand + b"\0\0\0\0" + brand)
    mvhd = _full(b"mvhd", struct.pack(">IIII", 0, 0, 600, 600 * seconds) + b"\0" * 80)
    hdlr = _full(b"hdlr", b"\0\0\0\0vide" + b"\0" * 13)
    entry = _box(codec, b"\0" * 6 + b"\0\x01" + b"\0" * 16 + struct.pack(">HH", w, h) + b"\0" * 50)
    stsd = _full(b"stsd", struct.pack(">I", 1) + entry)
    trak = _box(b"trak", _box(b"mdia", hdlr + _box(b"minf", _box(b"stbl", stsd))))
    return ftyp + _box(b"moov", mvhd + trak) + _box(b"mdat", b"\0" * 64)


def post(client, slug, name, content, **fields):
    data = {"moment": "bigwin_big", "part": "intro", "codec": "webm", "orientation": "any", **fields}
    data["file"] = SimpleUploadedFile(name, content)
    return client.post(f"/api/v1/master/games/{slug}/videos/", data, format="multipart")


def clip(name):
    return (CLIPS / name).read_bytes()


# --------------------------------------------------------------------------- #
def test_only_master(fs_game):
    user = get_user_model().objects.create_user("p@test.local", "p@test.local", "x")
    client = APIClient()
    client.force_authenticate(user=user)
    url = f"/api/v1/master/games/{fs_game.slug}/videos/"
    assert client.get(url).status_code == 403
    assert post(client, fs_game.slug, "a.webm", clip("vp9_alpha.webm")).status_code == 403
    video = GameVideo.objects.create(
        game=fs_game, moment="jackpot", part="loop", codec="webm", file="themes/video/x.webm", size_bytes=1
    )
    assert client.delete(f"{url}{video.id}/").status_code == 403
    assert APIClient().get(url).status_code in (401, 403)


def test_upload_webm_with_alpha(master_client, fs_game, media_root):
    resp = post(master_client, fs_game.slug, "Mi Clip (final).webm", clip("vp9_alpha.webm"))
    assert resp.status_code == 201, resp.content
    row = resp.json()
    assert (row["moment"], row["part"], row["codec"], row["orientation"]) == ("bigwin_big", "intro", "webm", "any")
    assert (row["width"], row["height"], row["duration_ms"]) == (64, 64, 500)
    assert row["size_bytes"] == len(clip("vp9_alpha.webm"))
    video = GameVideo.objects.get(id=row["id"])
    name = Path(video.file.name)
    assert name.parent == Path("themes/video") and name.suffix == ".webm"
    assert name.name.startswith(f"{fs_game.slug}-bigwin_big-intro-any-")
    assert (media_root / video.file.name).exists()
    assert row["url"] == video.file.url

    listing = master_client.get(f"/api/v1/master/games/{fs_game.slug}/videos/").json()
    assert [v["id"] for v in listing["videos"]] == [row["id"]]
    # Las reglas por momento van en la respuesta para que el panel no las duplique.
    big = listing["moments"]["bigwin_big"]
    assert big["parts"] == ["intro", "loop", "outro"] and big["codecs"] == ["webm", "hevc"]
    assert big["transparent"] is True and big["max_bytes"] == 4 * 1024 * 1024
    assert listing["moments"]["fs_background"]["codecs"] == ["mp4"]
    # Partes que pueden faltar sin que el panel avise (el bucle de la entrada a free spins).
    assert big["optional_parts"] == []
    assert listing["moments"]["fs_intro"]["optional_parts"] == ["loop"]


def test_webm_without_alpha_rejected_for_transparent_moment(master_client, fs_game):
    resp = post(master_client, fs_game.slug, "a.webm", clip("vp9_opaque.webm"))
    assert resp.status_code == 400
    assert "alfa" in resp.json()["detail"]
    assert not GameVideo.objects.exists()


def test_fake_signature_rejected(master_client, fs_game):
    resp = post(master_client, fs_game.slug, "a.webm", HTML)
    assert resp.status_code == 400, resp.content
    assert not GameVideo.objects.exists()


def test_oversized_celebration_rejected(master_client, fs_game):
    big = clip("vp9_alpha.webm")
    big += b"\0" * (4 * 1024 * 1024 + 1 - len(big))
    resp = post(master_client, fs_game.slug, "a.webm", big)
    assert resp.status_code == 400
    assert "4 MB" in resp.json()["detail"]


@pytest.mark.parametrize(
    "fields",
    [
        {"moment": "nope"},
        {"moment": "fs_background", "part": "intro", "codec": "mp4"},  # el fondo solo tiene bucle
        {"codec": "mp4"},  # una celebración necesita transparencia
        {"orientation": "portrait"},  # las celebraciones son cuadradas: una sola versión
        {"moment": "fs_intro", "codec": "webm"},  # pantalla completa: MP4
    ],
)
def test_slot_must_follow_moment_rules(master_client, fs_game, fields):
    resp = post(master_client, fs_game.slug, "a.webm", clip("vp9_alpha.webm"), **fields)
    assert resp.status_code == 400, resp.content
    assert not GameVideo.objects.exists()


def test_fullscreen_mp4_checks_orientation(master_client, fs_game):
    slot = {"moment": "fs_intro", "part": "intro", "codec": "mp4"}
    bad = post(master_client, fs_game.slug, "a.mp4", clip("h264_portrait_faststart.mp4"), orientation="landscape", **slot)
    assert bad.status_code == 400
    assert "horizontal" in bad.json()["detail"]
    ok = post(master_client, fs_game.slug, "a.mp4", clip("h264_landscape.mp4"), orientation="landscape", **slot)
    assert ok.status_code == 201, ok.content
    assert ok.json()["url"].endswith(".mp4")


def test_hevc_mov_accepted_and_hev1_rejected(master_client, fs_game):
    ok = post(master_client, fs_game.slug, "clip.mov", synthetic_mov(), codec="hevc")
    assert ok.status_code == 201, ok.content
    assert ok.json()["url"].endswith(".mov")
    assert (ok.json()["width"], ok.json()["duration_ms"]) == (1080, 2000)

    bad = post(master_client, fs_game.slug, "clip.mov", synthetic_mov(codec=b"hev1"), codec="hevc", part="loop")
    assert bad.status_code == 400
    assert "hvc1" in bad.json()["detail"]


def test_hevc_too_big_in_pixels_or_seconds(master_client, fs_game):
    huge = post(master_client, fs_game.slug, "clip.mov", synthetic_mov(w=3840, h=2160), codec="hevc")
    assert huge.status_code == 400 and "3840" in huge.json()["detail"]
    long = post(master_client, fs_game.slug, "clip.mov", synthetic_mov(seconds=31), codec="hevc")
    assert long.status_code == 400 and "31.0 s" in long.json()["detail"]


def test_upload_replaces_same_slot_and_removes_old_file(
    master_client, fs_game, media_root, django_capture_on_commit_callbacks
):
    first = post(master_client, fs_game.slug, "a.webm", clip("vp9_alpha.webm"))
    old_path = media_root / GameVideo.objects.get(id=first.json()["id"]).file.name
    # El archivo viejo se borra al confirmar la transacción, no antes.
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        second = post(master_client, fs_game.slug, "b.webm", clip("vp9_alpha.webm"))
        assert old_path.exists()
    assert len(callbacks) == 1
    assert second.status_code == 200, second.content
    assert second.json()["id"] == first.json()["id"]
    assert GameVideo.objects.count() == 1
    new_path = media_root / GameVideo.objects.get().file.name
    assert new_path != old_path and new_path.exists()
    assert not old_path.exists()


def test_delete_removes_row_and_file(master_client, fs_game, media_root, django_capture_on_commit_callbacks):
    row = post(master_client, fs_game.slug, "a.webm", clip("vp9_alpha.webm")).json()
    path = media_root / GameVideo.objects.get(id=row["id"]).file.name
    with django_capture_on_commit_callbacks(execute=True):
        resp = master_client.delete(f"/api/v1/master/games/{fs_game.slug}/videos/{row['id']}/")
    assert resp.status_code == 204
    assert not GameVideo.objects.exists()
    assert not path.exists()


def test_delete_checks_the_game(master_client, fs_game):
    other = make_fs_game(slug="otro")
    row = post(master_client, other.slug, "a.webm", clip("vp9_alpha.webm")).json()
    resp = master_client.delete(f"/api/v1/master/games/{fs_game.slug}/videos/{row['id']}/")
    assert resp.status_code == 404
    assert GameVideo.objects.filter(id=row["id"]).exists()
