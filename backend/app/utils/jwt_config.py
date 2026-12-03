"""Configuração centralizada do JWT.

Única leitura de SECRET_KEY na aplicação. Não há valor padrão: a chave é
obrigatória em todos os ambientes e deve atender à política abaixo. As
mensagens de erro nunca incluem o valor da chave.

Gerar uma chave adequada (não versionar o resultado):
    python -c "import secrets; print(secrets.token_urlsafe(64))"
"""

import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Mapping, Optional

ALGORITHM = "HS256"
DEFAULT_ACCESS_TOKEN_EXPIRE_MINUTES = 10080

SECRET_KEY_MIN_LENGTH = 32
SECRET_KEY_MIN_DISTINCT_CHARS = 10


class JWTConfigError(RuntimeError):
    """Configuração JWT ausente ou inválida."""


@dataclass(frozen=True)
class JWTSettings:
    secret_key: str = field(repr=False)
    algorithm: str
    access_token_expire_minutes: int


def validate_secret_key(value: Optional[str]) -> str:
    """Valida a chave de assinatura sem expor seu valor."""
    if value is None:
        raise JWTConfigError(
            "SECRET_KEY não definida: configure a variável de ambiente antes de iniciar a aplicação."
        )
    if not value.strip():
        raise JWTConfigError("SECRET_KEY vazia ou composta apenas por espaços.")
    if value != value.strip():
        raise JWTConfigError("SECRET_KEY contém espaços ou quebras de linha nas extremidades.")
    if len(value) < SECRET_KEY_MIN_LENGTH:
        raise JWTConfigError(
            f"SECRET_KEY deve ter pelo menos {SECRET_KEY_MIN_LENGTH} caracteres."
        )
    if len(set(value)) < SECRET_KEY_MIN_DISTINCT_CHARS:
        raise JWTConfigError(
            f"SECRET_KEY deve ter pelo menos {SECRET_KEY_MIN_DISTINCT_CHARS} caracteres distintos."
        )
    return value


def load_jwt_settings(environ: Mapping[str, str]) -> JWTSettings:
    """Monta a configuração JWT a partir das variáveis informadas."""
    secret_key = validate_secret_key(environ.get("SECRET_KEY"))
    expire_minutes = int(
        environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", DEFAULT_ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    return JWTSettings(
        secret_key=secret_key,
        algorithm=ALGORITHM,
        access_token_expire_minutes=expire_minutes,
    )


@lru_cache(maxsize=1)
def get_jwt_settings() -> JWTSettings:
    """Configuração JWT do processo, validada uma única vez."""
    return load_jwt_settings(os.environ)
