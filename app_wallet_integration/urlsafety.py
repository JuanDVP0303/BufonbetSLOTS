"""
Defensa contra SSRF en la URL de la billetera seamless.

La URL la escribe el operador (o el master) y el servidor le hace POST. Sin control, servía
para que este servidor llamara a servicios internos: 127.0.0.1, la red privada o los
metadatos de la nube. Reglas:
  - solo http o https, con host y sin credenciales en la URL;
  - TODAS las IP a las que resuelve el host deben ser públicas (`is_global`);
  - se comprueba al guardar y otra vez antes de cada llamada (el DNS puede cambiar);
  - el cliente no sigue redirecciones (ver wallet.py).

`WALLET_ALLOW_PRIVATE_HOSTS=True` desactiva la comprobación de IP: solo para probar en local
contra una billetera de mentira.
"""
import ipaddress
import socket
from urllib.parse import urlsplit

from django.conf import settings


class UnsafeWalletUrl(ValueError):
    """La URL no se acepta. El mensaje se puede mostrar al operador."""


def _is_public(ip_text):
    ip = ipaddress.ip_address(ip_text.split("%", 1)[0])  # quita el ámbito IPv6 (fe80::1%eth0)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def check_wallet_url(url):
    """Lanza UnsafeWalletUrl si el servidor no debe llamar a `url`."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise UnsafeWalletUrl("La URL de la billetera no es válida.") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeWalletUrl("La URL de la billetera debe empezar por https:// (o http://) y tener un host.")
    if parts.username or parts.password:
        raise UnsafeWalletUrl("La URL de la billetera no puede llevar usuario ni contraseña.")
    if getattr(settings, "WALLET_ALLOW_PRIVATE_HOSTS", False):
        return
    port = port or (443 if parts.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(parts.hostname, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        raise UnsafeWalletUrl(f"No se pudo resolver el host {parts.hostname}.") from None
    addresses = {info[4][0] for info in infos}
    if not addresses or not all(_is_public(a) for a in addresses):
        raise UnsafeWalletUrl(
            "La URL de la billetera apunta a una dirección interna o reservada; usa un host público."
        )
