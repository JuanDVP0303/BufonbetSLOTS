"""build_theme entrega al cliente los videos de cinemáticas del casino (F1)."""
import pytest
from django.core.files.base import ContentFile

from app_game.models import GameVideo
from app_game.services import build_theme

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def add_video(game, moment, part, codec, orientation="any"):
    video = GameVideo(game=game, moment=moment, part=part, codec=codec, orientation=orientation, size_bytes=1)
    video.file.save(f"{moment}-{part}-{orientation}.{codec}", ContentFile(b"x"), save=True)
    return video


def test_no_videos(fs_game):
    assert build_theme(fs_game)["videos"] == {}


def test_videos_grouped_by_moment_part_orientation_codec(fs_game):
    webm = add_video(fs_game, "bigwin_big", "intro", "webm")
    hevc = add_video(fs_game, "bigwin_big", "intro", "hevc")
    loop = add_video(fs_game, "bigwin_big", "loop", "webm")
    land = add_video(fs_game, "fs_background", "loop", "mp4", "landscape")
    port = add_video(fs_game, "fs_background", "loop", "mp4", "portrait")

    assert build_theme(fs_game)["videos"] == {
        "bigwin_big": {
            "intro": {"any": {"webm": webm.file.url, "hevc": hevc.file.url}},
            "loop": {"any": {"webm": loop.file.url}},
        },
        "fs_background": {"loop": {"landscape": {"mp4": land.file.url}, "portrait": {"mp4": port.file.url}}},
    }


def test_other_casino_videos_do_not_leak(fs_game):
    from app_game.tests.factories import make_fs_game

    other = make_fs_game(slug="otro")
    add_video(other, "jackpot", "loop", "webm")
    assert build_theme(fs_game)["videos"] == {}
