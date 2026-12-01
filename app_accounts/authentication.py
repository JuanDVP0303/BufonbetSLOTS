"""
Autenticación de las cuentas (master, operador, jugador interno) por JWT.

El navegador lo lleva en una cookie HttpOnly (S12): JavaScript no puede leerla, así que un
XSS no se la puede llevar. Los clientes de API (y los tests) pueden seguir mandándolo en
`Authorization: Bearer`.

CSRF: la cookie es SameSite=Strict, pero *.gangabet.mx cuenta como "mismo sitio", así que
las peticiones que cambian algo y se autentican por cookie exigen X-Requested-With. Un
formulario de otra web no puede ponerla y, con CORS cerrado, un fetch de otro origen
tampoco (la cabecera obliga a una petición previa CORS que se deniega).
"""
from django.conf import settings
from rest_framework import exceptions
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_HEADER_VALUE = "XMLHttpRequest"


class CookieJWTAuthentication(JWTAuthentication):
    def authenticate(self, request):
        if self.get_header(request) is not None:
            return super().authenticate(request)  # Bearer (clientes de API)
        raw = request.COOKIES.get(settings.AUTH_COOKIE_NAME)
        if not raw:
            return None
        try:
            validated = self.get_validated_token(raw.encode())
        except (InvalidToken, TokenError):
            return None  # cookie caducada o ajena: como si no hubiera sesión
        if request.method not in SAFE_METHODS and request.META.get("HTTP_X_REQUESTED_WITH") != CSRF_HEADER_VALUE:
            raise exceptions.PermissionDenied("Falta la cabecera X-Requested-With (protección CSRF).")
        return self.get_user(validated), validated
