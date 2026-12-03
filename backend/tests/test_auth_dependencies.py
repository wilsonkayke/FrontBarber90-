"""Testes unitários diretos de get_current_user, get_admin e get_barbeiro
(app.dependencies.auth).

As funções são chamadas diretamente, sem HTTP, TestClient, WebSocket,
routers ou banco. A validação ponta a ponta das respostas de autenticação
exige a API em ambiente isolado e não é coberta aqui. Nenhuma chave ou token
é exibido.
"""

import importlib
import secrets
import sys
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from jose import jwt

MODULES = ("app.utils.jwt_config", "app.utils.jwt_handler", "app.dependencies.auth")
USER_ID = "64b7f0c2a1b2c3d4e5f60718"


def _forget_modules():
    for name in MODULES:
        sys.modules.pop(name, None)


@pytest.fixture
def ctx(monkeypatch):
    """Ambiente com chave válida gerada em tempo de execução."""
    key = secrets.token_urlsafe(48)
    monkeypatch.setenv("SECRET_KEY", key)
    monkeypatch.delenv("ACCESS_TOKEN_EXPIRE_MINUTES", raising=False)
    _forget_modules()
    handler = importlib.import_module("app.utils.jwt_handler")
    auth = importlib.import_module("app.dependencies.auth")
    yield {"key": key, "handler": handler, "auth": auth}
    _forget_modules()


def _credentials(token):
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def _http_error(callable_, *args):
    with pytest.raises(HTTPException) as exc_info:
        callable_(*args)
    return exc_info.value.status_code, exc_info.value.detail


# ---------------------------------------------------------------- get_current_user

def test_get_current_user_retorna_payload_do_token_valido(ctx):
    token = ctx["handler"].create_access_token({"id": USER_ID, "role": "cliente"})
    payload = ctx["auth"].get_current_user(_credentials(token))
    assert payload["id"] == USER_ID
    assert payload["role"] == "cliente"
    assert "exp" in payload


def test_get_current_user_sem_credenciais(ctx):
    assert _http_error(ctx["auth"].get_current_user, None) == (401, "Token não fornecido")


def test_get_current_user_token_expirado(ctx):
    expired = jwt.encode(
        {"id": USER_ID, "role": "cliente", "exp": datetime.utcnow() - timedelta(minutes=1)},
        ctx["key"],
        algorithm="HS256",
    )
    assert _http_error(ctx["auth"].get_current_user, _credentials(expired)) == (401, "Token expirado")


@pytest.mark.parametrize("kind", ["outra-chave", "malformado", "assinatura-alterada"])
def test_get_current_user_token_invalido(ctx, kind):
    if kind == "outra-chave":
        token = jwt.encode(
            {"id": USER_ID, "role": "admin", "exp": datetime.utcnow() + timedelta(minutes=5)},
            secrets.token_urlsafe(48),
            algorithm="HS256",
        )
    elif kind == "malformado":
        token = "nao-e-um-jwt"
    else:
        valid = ctx["handler"].create_access_token({"id": USER_ID, "role": "cliente"})
        head, body, sig = valid.split(".")
        token = ".".join([head, body, ("A" if sig[0] != "A" else "B") + sig[1:]])
    assert _http_error(ctx["auth"].get_current_user, _credentials(token)) == (401, "Token inválido")


def test_get_current_user_com_configuracao_invalida_nao_mascara_o_erro(ctx, monkeypatch):
    """Configuração inválida impede a operação (JWTConfigError), sem fallback."""
    token = ctx["handler"].create_access_token({"id": USER_ID, "role": "cliente"})
    monkeypatch.delenv("SECRET_KEY", raising=False)
    _forget_modules()
    auth = importlib.import_module("app.dependencies.auth")
    config_module = sys.modules["app.utils.jwt_config"]
    with pytest.raises(config_module.JWTConfigError):
        auth.get_current_user(_credentials(token))


# ---------------------------------------------------------------- get_admin

@pytest.mark.parametrize("role", ["admin", "ADMIN", " Admin "])
def test_get_admin_autoriza_admin(ctx, role):
    user = {"id": USER_ID, "role": role}
    assert ctx["auth"].get_admin(user) is user


@pytest.mark.parametrize("user", [
    pytest.param({"id": USER_ID, "role": "cliente"}, id="cliente"),
    pytest.param({"id": USER_ID, "role": "barbeiro"}, id="barbeiro"),
    pytest.param({"id": USER_ID, "role": ""}, id="role-vazio"),
    pytest.param({"id": USER_ID}, id="sem-role"),
    pytest.param({"id": USER_ID, "role": None}, id="role-nulo"),
])
def test_get_admin_nega_demais_perfis(ctx, user):
    assert _http_error(ctx["auth"].get_admin, user) == (
        403, "Acesso permitido apenas para administradores"
    )


# ---------------------------------------------------------------- get_barbeiro

@pytest.mark.parametrize("role", ["barbeiro", "BARBEIRO", " Barbeiro "])
def test_get_barbeiro_autoriza_barbeiro(ctx, role):
    user = {"id": USER_ID, "role": role}
    assert ctx["auth"].get_barbeiro(user) is user


@pytest.mark.parametrize("user", [
    pytest.param({"id": USER_ID, "role": "cliente"}, id="cliente"),
    pytest.param({"id": USER_ID, "role": "admin"}, id="admin"),
    pytest.param({"id": USER_ID, "role": ""}, id="role-vazio"),
    pytest.param({"id": USER_ID}, id="sem-role"),
])
def test_get_barbeiro_nega_demais_perfis(ctx, user):
    assert _http_error(ctx["auth"].get_barbeiro, user) == (
        403, "Acesso permitido apenas para barbeiros"
    )


# ---------------------------------------------------------------- encadeamento

def test_token_emitido_para_admin_passa_por_get_current_user_e_get_admin(ctx):
    token = ctx["handler"].create_access_token({"id": USER_ID, "role": "admin"})
    user = ctx["auth"].get_current_user(_credentials(token))
    assert ctx["auth"].get_admin(user)["role"] == "admin"
    assert _http_error(ctx["auth"].get_barbeiro, user)[0] == 403
