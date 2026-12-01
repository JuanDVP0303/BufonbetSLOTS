"""
S10: producción NO debe arrancar sin una SECRET_KEY propia (con ella se firman los
tokens del iframe). Cada caso importa los settings en un proceso aparte, con un entorno
controlado y SIN leer .env (DJANGO_SKIP_DOTENV), para no depender del entorno local.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parent.parent.parent
OLD_PLACEHOLDER = "unsafe-dev-key-CHANGE-ME"
REAL_KEY = "k" * 64


def _import_settings(module, secret=None):
    env = {k: v for k, v in os.environ.items() if k not in ("DJANGO_SECRET_KEY", "DJANGO_SETTINGS_MODULE")}
    env["DJANGO_SKIP_DOTENV"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if secret is not None:
        env["DJANGO_SECRET_KEY"] = secret
    code = f"import {module} as s; print('KEY=' + s.SECRET_KEY)"
    return subprocess.run(
        [sys.executable, "-c", code], cwd=BASE_DIR, env=env, capture_output=True, text=True, timeout=60
    )


@pytest.mark.parametrize("secret", [None, "", OLD_PLACEHOLDER])
def test_production_refuses_to_start_without_a_real_secret_key(secret):
    proc = _import_settings("config.settings.production", secret)
    assert proc.returncode != 0, proc.stdout
    assert "ImproperlyConfigured" in proc.stderr
    assert "DJANGO_SECRET_KEY" in proc.stderr


def test_production_uses_the_configured_secret_key():
    proc = _import_settings("config.settings.production", REAL_KEY)
    assert proc.returncode == 0, proc.stderr
    assert f"KEY={REAL_KEY}" in proc.stdout


def test_development_still_starts_without_secret_key():
    proc = _import_settings("config.settings.development")
    assert proc.returncode == 0, proc.stderr
    assert "KEY=" in proc.stdout and proc.stdout.strip() != "KEY="


def _import_with_hosts(hosts):
    env = {k: v for k, v in os.environ.items() if k not in ("DJANGO_SETTINGS_MODULE",)}
    env.update(DJANGO_SKIP_DOTENV="1", PYTHONDONTWRITEBYTECODE="1", DJANGO_SECRET_KEY=REAL_KEY,
               DJANGO_ALLOWED_HOSTS=hosts)
    code = "import config.settings.production as s; print('HOSTS=' + ','.join(s.ALLOWED_HOSTS))"
    return subprocess.run(
        [sys.executable, "-c", code], cwd=BASE_DIR, env=env, capture_output=True, text=True, timeout=60
    )


@pytest.mark.parametrize("hosts", ["*", "motorprueba.gangabet.mx,*"])
def test_production_refuses_wildcard_allowed_hosts(hosts):
    """Con ALLOWED_HOSTS=* Django acepta cualquier cabecera Host (envenenamiento de enlaces
    absolutos, p. ej. la embed_url que se construye con el host de la petición)."""
    proc = _import_with_hosts(hosts)
    assert proc.returncode != 0, proc.stdout
    assert "DJANGO_ALLOWED_HOSTS" in proc.stderr


def test_production_accepts_explicit_hosts():
    proc = _import_with_hosts("motorprueba.gangabet.mx")
    assert proc.returncode == 0, proc.stderr
    assert "HOSTS=motorprueba.gangabet.mx" in proc.stdout


def test_production_logs_errors_to_stderr():
    """Con DEBUG=False, el LOGGING por defecto de Django solo escribe en consola si DEBUG y
    manda los 500 por correo (no configurado): en producción los errores no quedaban en
    ningún log. Se comprueba emitiendo un error con la configuración de producción."""
    env = {k: v for k, v in os.environ.items() if k not in ("DJANGO_SETTINGS_MODULE",)}
    env.update(DJANGO_SKIP_DOTENV="1", PYTHONDONTWRITEBYTECODE="1", DJANGO_SECRET_KEY=REAL_KEY,
               DJANGO_ALLOWED_HOSTS="motorprueba.gangabet.mx",
               DJANGO_SETTINGS_MODULE="config.settings.production")
    code = (
        "import django, logging; django.setup(); "
        "logging.getLogger('django.request').error('ERROR-500-DE-PRUEBA'); "
        "logging.getLogger('app_game.api').warning('AVISO-BILLETERA-DE-PRUEBA')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=BASE_DIR, env=env, capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 0, proc.stderr
    assert "ERROR-500-DE-PRUEBA" in proc.stderr
    assert "AVISO-BILLETERA-DE-PRUEBA" in proc.stderr
