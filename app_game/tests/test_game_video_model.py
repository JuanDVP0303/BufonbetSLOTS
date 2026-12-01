"""Modelo de videos de cinemáticas por casino (docs/PLAN_VIDEOS.md, F1)."""
import pytest
from django.db import IntegrityError, transaction

from app_game.models import (
    VIDEO_MOMENT_RULES,
    GameVideo,
    VideoCodec,
    VideoMoment,
    VideoOrientation,
    VideoPart,
)

pytestmark = pytest.mark.django_db


def test_every_moment_has_rules():
    assert set(VIDEO_MOMENT_RULES) == set(VideoMoment.values)
    for moment, rule in VIDEO_MOMENT_RULES.items():
        assert set(rule.parts) <= set(VideoPart.values), moment
        assert set(rule.codecs) <= set(VideoCodec.values), moment
        assert set(rule.orientations) <= set(VideoOrientation.values), moment
        # Con transparencia hacen falta WebM (Chrome/Android) y HEVC (Safari); sin ella, MP4.
        expected = {"webm", "hevc"} if rule.transparent else {"mp4"}
        assert set(rule.codecs) == expected, moment


def test_celebrations_are_transparent_with_three_parts():
    for moment in ("bigwin_big", "bigwin_mega", "bigwin_super", "jackpot"):
        rule = VIDEO_MOMENT_RULES[moment]
        assert rule.transparent and rule.parts == ("intro", "loop", "outro")
    assert VIDEO_MOMENT_RULES["fs_background"].parts == ("loop",)


def test_one_file_per_slot(fs_game):
    slot = dict(game=fs_game, moment="bigwin_big", part="intro", codec="webm", orientation="any")
    GameVideo.objects.create(file="themes/video/a.webm", size_bytes=10, **slot)
    with pytest.raises(IntegrityError), transaction.atomic():
        GameVideo.objects.create(file="themes/video/b.webm", size_bytes=10, **slot)
    # Otro códec del mismo momento y parte sí cabe.
    GameVideo.objects.create(file="themes/video/c.mov", size_bytes=10, **{**slot, "codec": "hevc"})
    assert fs_game.videos.count() == 2
