"""Validador DRF que aplica AUTH_PASSWORD_VALIDATORS (longitud mínima, contraseñas comunes,
solo números, parecida al email). Configurados en settings pero, sin esto, ningún
serializer los usaba."""
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from rest_framework import serializers


def strong_password(value):
    try:
        validate_password(value)
    except ValidationError as exc:
        raise serializers.ValidationError(list(exc.messages)) from None
