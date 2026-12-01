"""La subida de assets del master aceptaba cualquier archivo con cualquier nombre.

/media/ se sirve desde el mismo dominio que el juego: un `logo` llamado `x.html` con HTML
dentro quedaba publicado como página del dominio (XSS almacenado). Ahora se comprueba el
contenido real (firma), la extensión y el tamaño, y el archivo se guarda con un nombre
generado por el servidor.
"""
import io
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from app_game.models import BackgroundType, Game

pytestmark = pytest.mark.django_db

MEDIA = Path(__file__).parent / "clips"
HTML = b"<!doctype html><script>alert(document.cookie)</script>"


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


def png_bytes(fmt="PNG"):
    buf = io.BytesIO()
    Image.new("RGBA" if fmt != "JPEG" else "RGB", (4, 4), (255, 0, 0)).save(buf, format=fmt)
    return buf.getvalue()


def upload(client, slug, field, name, content):
    return client.post(
        f"/api/v1/master/games/{slug}/asset/{field}/",
        {"file": SimpleUploadedFile(name, content)},
        format="multipart",
    )


def test_rejects_html_named_html(master_client, fs_game):
    resp = upload(master_client, fs_game.slug, "logo", "evil.html", HTML)
    assert resp.status_code == 400, resp.content
    fs_game.refresh_from_db()
    assert not fs_game.logo


def test_rejects_html_disguised_as_png(master_client, fs_game):
    resp = upload(master_client, fs_game.slug, "logo", "logo.png", HTML)
    assert resp.status_code == 400, resp.content
    fs_game.refresh_from_db()
    assert not fs_game.logo


def test_rejects_svg_image(master_client, fs_game):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    resp = upload(master_client, fs_game.slug, "logo", "logo.svg", svg)
    assert resp.status_code == 400, resp.content


def test_accepts_real_png_and_names_it_server_side(master_client, fs_game):
    resp = upload(master_client, fs_game.slug, "logo", "../../mi logo<x>.png", png_bytes())
    assert resp.status_code == 200, resp.content
    fs_game.refresh_from_db()
    name = Path(fs_game.logo.name)
    assert name.suffix == ".png"
    assert name.name.startswith(f"{fs_game.slug}-logo-")
    assert resp.json()["url"].endswith(name.name)


def test_image_extension_follows_real_format(master_client, fs_game):
    """Un JPEG con extensión .png se guarda como .jpg (el tipo lo decide el contenido)."""
    resp = upload(master_client, fs_game.slug, "logo", "foto.png", png_bytes("JPEG"))
    assert resp.status_code == 200, resp.content
    fs_game.refresh_from_db()
    assert fs_game.logo.name.endswith(".jpg")


def test_accepts_gif_for_animated_fields(master_client, fs_game):
    resp = upload(master_client, fs_game.slug, "jackpot_mascot", "mascota.gif", png_bytes("GIF"))
    assert resp.status_code == 200, resp.content


def test_rejects_video_as_background_image(master_client, fs_game):
    resp = upload(
        master_client, fs_game.slug, "background_image", "fondo.webm", (MEDIA / "vp9_opaque.webm").read_bytes()
    )
    assert resp.status_code == 400, resp.content


def test_rejects_fake_background_video(master_client, fs_game):
    resp = upload(master_client, fs_game.slug, "background_video", "fondo.mp4", HTML)
    assert resp.status_code == 400, resp.content
    fs_game.refresh_from_db()
    assert not fs_game.background_video


def test_accepts_background_video_and_switches_type(master_client, fs_game):
    resp = upload(
        master_client, fs_game.slug, "background_video", "fondo.mp4", (MEDIA / "h264_landscape.mp4").read_bytes()
    )
    assert resp.status_code == 200, resp.content
    fs_game.refresh_from_db()
    assert fs_game.background_video.name.endswith(".mp4")
    assert fs_game.background_type == BackgroundType.VIDEO


def test_rejects_oversized_background_video(master_client, fs_game):
    from app_game.uploads import MAX_BACKGROUND_VIDEO_BYTES

    big = (MEDIA / "vp9_opaque.webm").read_bytes()
    big += b"\0" * (MAX_BACKGROUND_VIDEO_BYTES + 1 - len(big))
    resp = upload(master_client, fs_game.slug, "background_video", "fondo.webm", big)
    assert resp.status_code == 400, resp.content
    assert "MB" in resp.json()["detail"]


def test_music_track_needs_audio_signature(master_client, fs_game):
    assert upload(master_client, fs_game.slug, "music_track", "musica.mp3", HTML).status_code == 400
    mp3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" + b"\0" * 400
    resp = upload(master_client, fs_game.slug, "music_track", "musica.mp3", mp3)
    assert resp.status_code == 200, resp.content
    fs_game.refresh_from_db()
    assert fs_game.music_track.name.endswith(".mp3")


def test_symbol_sprite_is_validated_too(master_client, fs_game):
    url = f"/api/v1/master/games/{fs_game.slug}/symbols/A/asset/"
    bad = master_client.post(url, {"image": SimpleUploadedFile("a.html", HTML)}, format="multipart")
    assert bad.status_code == 400, bad.content
    good = master_client.post(url, {"image": SimpleUploadedFile("a.png", png_bytes())}, format="multipart")
    assert good.status_code == 200, good.content
    assert good.json()["image_url"].endswith(".png")


def test_non_master_cannot_upload(fs_game):
    user = get_user_model().objects.create_user("p@test.local", "p@test.local", "x")
    client = APIClient()
    client.force_authenticate(user=user)
    assert upload(client, fs_game.slug, "logo", "logo.png", png_bytes()).status_code == 403
    assert Game.objects.get(pk=fs_game.pk).logo.name in ("", None)
