from django.test import override_settings

from common.checks import shared_cache_for_throttling


def test_deploy_check_warns_on_local_memory_cache():
    with override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}):
        assert [w.id for w in shared_cache_for_throttling(None)] == ["common.W001"]


def test_deploy_check_accepts_redis_cache():
    redis = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": "redis://x:6379/1"}}
    with override_settings(CACHES=redis):
        assert shared_cache_for_throttling(None) == []
