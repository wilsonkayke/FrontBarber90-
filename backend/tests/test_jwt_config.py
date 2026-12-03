"""Testes diretos da configuração centralizada (app.utils.jwt_config).

O comportamento observável de emissão e validação de tokens é coberto pelos
testes de test_jwt_tokens.py.
Nenhuma chave é exibida: as chaves são geradas em tempo de execução.
"""

import secrets

import pytest

from app.utils import jwt_config
from app.utils.jwt_config import (
    JWTConfigError,
    get_jwt_settings,
    load_jwt_settings,
    validate_secret_key,
)


def _valid_key():
    return secrets.token_urlsafe(48)


@pytest.mark.parametrize(
    "environ",
    [
        pytest.param({}, id="ausente"),
        pytest.param({"SECRET_KEY": ""}, id="vazia"),
        pytest.param({"SECRET_KEY": "    "}, id="apenas-espacos"),
    ],
)
def test_chave_ausente_ou_vazia_e_rejeitada(environ):
    with pytest.raises(JWTConfigError):
        load_jwt_settings(environ)


def test_politica_minima_da_chave():
    assert jwt_config.SECRET_KEY_MIN_LENGTH == 32
    assert jwt_config.SECRET_KEY_MIN_DISTINCT_CHARS == 10
    with pytest.raises(JWTConfigError):
        validate_secret_key(_valid_key()[:31])
    with pytest.raises(JWTConfigError):
        validate_secret_key(("abcdefghi" * 5)[:40])
    assert validate_secret_key(("abcdefghij" * 4)[:32]) == ("abcdefghij" * 4)[:32]


def test_mensagens_de_erro_nao_expoem_a_chave():
    for candidate in (_valid_key()[:20], " " + _valid_key(), ("abcdefghi" * 5)[:40]):
        with pytest.raises(JWTConfigError) as exc_info:
            validate_secret_key(candidate)
        assert (candidate.strip() in str(exc_info.value)) is False


def test_configuracao_valida_preserva_algoritmo_e_duracao_padrao():
    key = _valid_key()
    settings = load_jwt_settings({"SECRET_KEY": key})
    assert settings.algorithm == "HS256"
    assert settings.access_token_expire_minutes == 10080
    assert (settings.secret_key == key) is True


def test_duracao_configuravel_preservada():
    settings = load_jwt_settings({"SECRET_KEY": _valid_key(), "ACCESS_TOKEN_EXPIRE_MINUTES": "60"})
    assert settings.access_token_expire_minutes == 60


def test_representacao_nao_expoe_a_chave():
    key = _valid_key()
    settings = load_jwt_settings({"SECRET_KEY": key})
    assert (key in repr(settings)) is False
    assert (key in str(settings)) is False


def test_get_jwt_settings_le_o_ambiente_e_usa_cache(monkeypatch):
    key = _valid_key()
    monkeypatch.setenv("SECRET_KEY", key)
    get_jwt_settings.cache_clear()
    try:
        first = get_jwt_settings()
        assert (first.secret_key == key) is True
        monkeypatch.setenv("SECRET_KEY", _valid_key())
        assert get_jwt_settings() is first
    finally:
        get_jwt_settings.cache_clear()


def test_get_jwt_settings_sem_chave_falha(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    get_jwt_settings.cache_clear()
    try:
        with pytest.raises(JWTConfigError):
            get_jwt_settings()
    finally:
        get_jwt_settings.cache_clear()


@pytest.mark.parametrize("valor", ["abc", "7d", "", "1.5"], ids=["texto", "sufixo", "vazio", "decimal"])
def test_duracao_nao_conversivel_para_inteiro_gera_value_error(valor):
    """Comportamento preservado: a conversão com int() gera ValueError;
    a duração não é validada além disso."""
    with pytest.raises(ValueError):
        load_jwt_settings({"SECRET_KEY": _valid_key(), "ACCESS_TOKEN_EXPIRE_MINUTES": valor})


def test_duracao_invalida_no_ambiente_gera_value_error(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", _valid_key())
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "abc")
    get_jwt_settings.cache_clear()
    try:
        with pytest.raises(ValueError):
            get_jwt_settings()
    finally:
        get_jwt_settings.cache_clear()


def test_duracao_padrao_quando_variavel_ausente():
    settings = load_jwt_settings({"SECRET_KEY": _valid_key()})
    assert settings.access_token_expire_minutes == jwt_config.DEFAULT_ACCESS_TOKEN_EXPIRE_MINUTES == 10080
