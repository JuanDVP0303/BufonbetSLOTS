"""El admin de Django estaba publicado en producción (/admin/ pasa por nginx) y su login no
tiene el límite de intentos del login de la API: se podía probar contraseñas de las
cuentas master sin freno. Ahora se monta solo si ADMIN_ENABLED, que en producción está
apagado salvo DJANGO_ADMIN_ENABLED=1.
"""
import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.test import Client
from django.urls import clear_url_caches

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _admin_enabled(module, flag=None):
    env = {k: v for k, v in os.environ.items() if k not in ("DJANGO_ADMIN_ENABLED", "DJANGO_SETTINGS_MODULE")}
    env.update(DJANGO_SKIP_DOTENV="1", PYTHONDONTWRITEBYTECODE="1", DJANGO_SECRET_KEY="k" * 64)
    if flag is not None:
        env["DJANGO_ADMIN_ENABLED"] = flag
    proc = subprocess.run(
        [sys.executable, "-c", f"import {module} as s; print(s.ADMIN_ENABLED)"],
        cwd=BASE_DIR, env=env, capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def test_production_hides_admin_by_default():
    assert _admin_enabled("config.settings.production") == "False"
    assert _admin_enabled("config.settings.production", "1") == "True"


def test_development_keeps_admin():
    assert _admin_enabled("config.settings.development") == "True"


@pytest.fixture
def reload_urls():
    import config.urls

    def reload():
        clear_url_caches()
        importlib.reload(config.urls)

    yield reload
    reload()  # deja las URLs como estaban para el resto de tests


@pytest.mark.django_db
def test_admin_url_not_mounted_when_disabled(settings, reload_urls):
    settings.ADMIN_ENABLED = False
    reload_urls()
    assert Client().get("/admin/login/").status_code == 404

    settings.ADMIN_ENABLED = True
    reload_urls()
    assert Client().get("/admin/login/").status_code == 200
