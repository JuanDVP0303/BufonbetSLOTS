"""Comprobaciones de despliegue (python manage.py check --deploy)."""
from django.conf import settings
from django.core.checks import Tags, Warning, register


@register(Tags.caches, deploy=True)
def shared_cache_for_throttling(app_configs, **kwargs):
    backend = settings.CACHES.get("default", {}).get("BACKEND", "")
    if backend.endswith("LocMemCache"):
        return [
            Warning(
                "La caché por defecto es de memoria local: cada worker de Gunicorn lleva su "
                "propio contador y los límites de frecuencia (giros, login) se multiplican "
                "por el número de workers.",
                hint="Define CACHE_URL=redis://host:6379/1 (ver docs/DEPLOYMENT.md §5).",
                id="common.W001",
            )
        ]
    return []
