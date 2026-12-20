"""Comportamento da assinatura e validação de tokens JWT.

Testes de caracterização: usam apenas as funções públicas de
app.utils.jwt_handler e app.dependencies.auth, de modo que também podem ser
executados contra o código anterior à correção. Nenhuma chave, token ou
credencial é exibido: as chaves são geradas em tempo de execução e as
asserções comparam apenas valores booleanos ou campos não sensíveis.
"""

import base64
import calendar
import hashlib
import hmac
import importlib
import json
import secrets
import string
import sys
import time
from datetime import datetime, timedelta

import pytest
import jwt

MODULES = ("app.utils.jwt_config", "app.utils.jwt_handler", "app.dependencies.auth")
_UNSET = object()

PAYLOAD = {"id": "64b7f0c2a1b2c3d4e5f60718", "role": "cliente"}


def _valid_key():
    return secrets.token_urlsafe(48)


def _forjar_hs256(claims, key):
    """Assina um token HS256 sem a biblioteca JWT (INF-16, decisão D6).

    O PyJWT 2.15 recusa emitir token com chave HMAC vazia (GHSA-pxh4-856f-4h89);
    o cenário precisa de um token forjado com a própria chave inválida para provar
    que a aplicação recusa a configuração antes de validar. Mesmo formato do
    python-jose: cabeçalho {"alg","typ"} ordenado e exp em segundos UTC.
    """
    def b64(dados):
        return base64.urlsafe_b64encode(dados).rstrip(b"=")

    claims = {k: calendar.timegm(v.utctimetuple()) if isinstance(v, datetime) else v
              for k, v in claims.items()}
    cabecalho = b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":"), sort_keys=True).encode())
    corpo = b64(json.dumps(claims, separators=(",", ":")).encode())
    entrada = cabecalho + b"." + corpo
    assinatura = b64(hmac.new(key.encode(), entrada, hashlib.sha256).digest())
    return (entrada + b"." + assinatura).decode()


def _forget_modules():
    for name in MODULES:
        sys.modules.pop(name, None)


@pytest.fixture
def load_jwt(monkeypatch):
    """Recarrega os módulos JWT com o ambiente informado."""

    def _load(secret=_UNSET, expire_minutes=None):
        if secret is _UNSET:
            monkeypatch.delenv("SECRET_KEY", raising=False)
        else:
            monkeypatch.setenv("SECRET_KEY", secret)
        if expire_minutes is None:
            monkeypatch.delenv("ACCESS_TOKEN_EXPIRE_MINUTES", raising=False)
        else:
            monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", str(expire_minutes))
        _forget_modules()
        handler = importlib.import_module("app.utils.jwt_handler")
        auth = importlib.import_module("app.dependencies.auth")
        return handler, auth

    yield _load
    _forget_modules()


def _assert_config_error(exc_info, secret):
    """A exceção é exatamente a JWTConfigError da instância atual (recarregada)
    de app.utils.jwt_config, e a mensagem não contém o valor configurado."""
    config_module = sys.modules.get("app.utils.jwt_config")
    assert config_module is not None
    assert exc_info.type is config_module.JWTConfigError
    if secret is not _UNSET and secret.strip():
        assert (secret.strip() in str(exc_info.value)) is False
        assert (secret in str(exc_info.value)) is False


def _invalid_keys():
    valid = _valid_key()
    short = _valid_key()[:31]
    low_variety = (string.ascii_lowercase[:9] * 6)[:48]
    return [
        pytest.param(_UNSET, id="ausente"),
        pytest.param("", id="vazia"),
        pytest.param("   ", id="apenas-espacos"),
        pytest.param("\t\n ", id="apenas-espacos-em-branco"),
        pytest.param(" " + valid, id="espaco-no-inicio"),
        pytest.param(valid + " ", id="espaco-no-fim"),
        pytest.param(valid + "\n", id="quebra-de-linha-no-fim"),
        pytest.param(short, id="curta-31-caracteres"),
        pytest.param(short[:10], id="curta-10-caracteres"),
        pytest.param(short[:23], id="curta-23-caracteres"),
        pytest.param(low_variety, id="baixa-variedade-9-distintos"),
    ]


@pytest.mark.parametrize("secret", _invalid_keys())
def test_configuracao_invalida_impede_emissao_de_token(load_jwt, secret):
    handler, _ = load_jwt(secret)
    with pytest.raises(Exception) as exc_info:
        handler.create_access_token(dict(PAYLOAD))
    _assert_config_error(exc_info, secret)


@pytest.mark.parametrize("secret", _invalid_keys())
def test_configuracao_invalida_impede_emissao_de_token_de_redefinicao(load_jwt, secret):
    handler, _ = load_jwt(secret)
    with pytest.raises(Exception) as exc_info:
        handler.create_reset_token("64b7f0c2a1b2c3d4e5f60718")
    _assert_config_error(exc_info, secret)


@pytest.mark.parametrize("secret", _invalid_keys())
def test_configuracao_invalida_impede_validacao_de_token(load_jwt, secret):
    key = secret.strip() if secret is not _UNSET else ""
    forged = _forjar_hs256(
        {**PAYLOAD, "role": "admin", "exp": datetime.utcnow() + timedelta(minutes=5)},
        key,
    )
    handler, auth = load_jwt(secret)
    with pytest.raises(Exception) as exc_info:
        auth.verify_token(forged)
    _assert_config_error(exc_info, secret)
    with pytest.raises(Exception) as exc_info:
        handler.verify_token(forged)
    _assert_config_error(exc_info, secret)


def test_chave_valida_emite_e_valida_token_de_acesso(load_jwt):
    handler, auth = load_jwt(_valid_key())
    token = handler.create_access_token(dict(PAYLOAD))
    payload = auth.verify_token(token)
    assert isinstance(payload, dict)
    assert payload["id"] == PAYLOAD["id"]
    assert payload["role"] == PAYLOAD["role"]
    assert jwt.get_unverified_header(token)["alg"] == "HS256"


def test_limites_da_politica_sao_aceitos(load_jwt):
    exactly_32_with_10_distinct = ("abcdefghij" * 4)[:32]
    handler, auth = load_jwt(exactly_32_with_10_distinct)
    token = handler.create_access_token(dict(PAYLOAD))
    assert isinstance(auth.verify_token(token), dict)


def test_duracao_padrao_do_token_de_acesso_e_sete_dias(load_jwt):
    key = _valid_key()
    handler, _ = load_jwt(key)
    before = time.time()
    token = handler.create_access_token(dict(PAYLOAD))
    exp = jwt.decode(token, key, algorithms=["HS256"])["exp"]
    expected = before + 10080 * 60
    assert abs(exp - expected) < 120


def test_duracao_do_token_de_acesso_respeita_a_configuracao(load_jwt):
    key = _valid_key()
    handler, _ = load_jwt(key, expire_minutes=60)
    before = time.time()
    token = handler.create_access_token(dict(PAYLOAD))
    exp = jwt.decode(token, key, algorithms=["HS256"])["exp"]
    assert abs(exp - (before + 60 * 60)) < 120


def test_token_assinado_com_outra_chave_e_rejeitado(load_jwt):
    handler, auth = load_jwt(_valid_key())
    token = handler.create_access_token(dict(PAYLOAD))
    handler2, auth2 = load_jwt(_valid_key())
    assert auth2.verify_token(token) is None
    assert handler2.verify_token(token) is None


def test_token_expirado(load_jwt):
    key = _valid_key()
    handler, auth = load_jwt(key)
    expired = jwt.encode(
        {**PAYLOAD, "exp": datetime.utcnow() - timedelta(minutes=1)},
        key,
        algorithm="HS256",
    )
    assert auth.verify_token(expired) == "expired"
    assert handler.verify_token(expired) is None


def test_token_malformado_e_rejeitado(load_jwt):
    handler, auth = load_jwt(_valid_key())
    assert auth.verify_token("nao-e-um-jwt") is None
    assert handler.verify_token("nao-e-um-jwt") is None


def test_token_com_algoritmo_none_e_rejeitado(load_jwt):
    import base64
    import json

    def b64(data):
        raw = json.dumps(data, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    handler, auth = load_jwt(_valid_key())
    exp = int(time.time()) + 300
    unsigned = b64({"alg": "none", "typ": "JWT"}) + "." + b64({**PAYLOAD, "exp": exp}) + "."
    assert auth.verify_token(unsigned) is None
    assert handler.verify_token(unsigned) is None


def test_token_de_redefinicao_valido(load_jwt):
    key = _valid_key()
    handler, _ = load_jwt(key)
    token = handler.create_reset_token("64b7f0c2a1b2c3d4e5f60718")
    assert handler.verify_reset_token(token) == "64b7f0c2a1b2c3d4e5f60718"
    claims = jwt.decode(token, key, algorithms=["HS256"])
    assert claims["type"] == "password_resert"
    assert abs(claims["exp"] - (time.time() + 15 * 60)) < 120


def test_token_de_acesso_nao_serve_como_token_de_redefinicao(load_jwt):
    handler, _ = load_jwt(_valid_key())
    access = handler.create_access_token(dict(PAYLOAD))
    assert handler.verify_reset_token(access) is None


def test_token_de_redefinicao_com_outra_chave_e_rejeitado(load_jwt):
    handler, _ = load_jwt(_valid_key())
    token = handler.create_reset_token("64b7f0c2a1b2c3d4e5f60718")
    handler2, _ = load_jwt(_valid_key())
    assert handler2.verify_reset_token(token) is None


def test_consumidores_usam_a_mesma_configuracao(load_jwt):
    """Token emitido pelo handler é aceito pela dependência de autenticação
    (também usada pelo WebSocket) e deixa de ser aceito quando a chave muda."""
    key = _valid_key()
    handler, auth = load_jwt(key)
    token = handler.create_access_token(dict(PAYLOAD))
    assert isinstance(auth.verify_token(token), dict)
    assert isinstance(handler.verify_token(token), dict)
    _, auth_other = load_jwt(_valid_key())
    assert auth_other.verify_token(token) is None
