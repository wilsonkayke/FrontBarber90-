"""INT01.4.1-B3 (PC-04): nome do usuário na resposta do login Google (LG-01 a LG-05).

Executa a rota real (extraída por AST) com coleção e verificador simulados: nenhuma rede, nenhum banco.
"""
import copy
import importlib
import secrets
import sys
import time

import jwt

from app.schemas.client_schema import GoogleLoginRequest
from test_google_identity import EMAIL, SUB, Clientes, _conduzir, _google, _idinfo, _req, _rotas

NOME = "João da Silva"
CAMPOS_ANTERIORES = {"id", "email", "role"}


def _vinculada(**kw):
    users = Clientes()
    conta = users.inserir(**{"email": EMAIL, "usuario": NOME, "role": "cliente", "google_auth": True, "google_sub": SUB, **kw})
    return users, conta


def _user(users, **kw):
    g, _ = _rotas(users, **kw)
    return _google(g)[1]["user"]


def test_lg01_nome_vem_do_registro_autenticado():
    users, conta = _vinculada()
    outra = users.inserir(email="outra@exemplo.com", usuario="Outra Pessoa", role="admin", google_sub="100000000000000000001")
    assert _user(users) == {"id": str(conta["_id"]), "email": EMAIL, "role": "cliente", "usuario": NOME}
    assert outra["usuario"] not in str(_user(users))
    novos = Clientes()  # conta criada no próprio login: o nome também é o gravado
    assert _user(novos)["usuario"] == novos.docs[0]["usuario"] == "Pessoa Ficticia"


def test_lg02_sem_nome_usa_o_email_do_banco():
    for nome in ("ausente", None, ""):
        users, conta = _vinculada(usuario=nome)
        if nome == "ausente":
            del conta["usuario"]
        # E-mail do banco, não o que veio agora do Google.
        resposta = _user(users, verificar=lambda t, c: _idinfo(email="novo.endereco@exemplo.com"))
        assert (resposta["usuario"], resposta["email"]) == (EMAIL, EMAIL), nome


def test_lg03_nome_enviado_pelo_navegador_e_ignorado():
    users, _ = _vinculada()
    g, registro = _rotas(users)
    corpo = {"token": "tok.sintetico", "usuario": "Forjado", "name": "Forjado", "nome": "Forjado", "user": {"usuario": "Forjado"}}
    dados = GoogleLoginRequest(**corpo)
    assert set(GoogleLoginRequest.model_fields) == {"token"} and dados.model_dump() == {"token": "tok.sintetico"}
    resposta = _conduzir(g["google_login"](dados, _req()))
    assert resposta["user"]["usuario"] == NOME and "Forjado" not in str(resposta)
    assert [t for t, _ in registro["tokens"]] == ["tok.sintetico"] and "Forjado" not in str(users.docs)


def test_lg04_mudanca_no_perfil_google_nao_altera_a_conta():
    users, _ = _vinculada()
    antes, escritas = copy.deepcopy(users.docs), list(users.escritas)
    for perfil in ({"name": "Nome Novo"}, {"name": ""}, {"name": "Nome Novo", "email": "novo.endereco@exemplo.com"}):
        resposta = _user(users, verificar=lambda t, c, p=perfil: _idinfo(**p))
        assert (resposta["usuario"], resposta["email"]) == (NOME, EMAIL)
        assert users.docs == antes and users.escritas == escritas


def test_lg05_jwt_e_contrato_anterior_preservados(monkeypatch):
    chave = secrets.token_urlsafe(48)
    monkeypatch.setenv("SECRET_KEY", chave)
    monkeypatch.delenv("ACCESS_TOKEN_EXPIRE_MINUTES", raising=False)
    modulos = ("app.utils.jwt_config", "app.utils.jwt_handler")
    originais = {m: sys.modules.pop(m, None) for m in modulos}
    try:
        handler = importlib.import_module("app.utils.jwt_handler")
        for role in ("cliente", "barbeiro", "admin"):
            users, conta = _vinculada(role=role, senha="HASH:x", telefone="000", reset_token_hash="interno")
            g, _ = _rotas(users)
            g["create_access_token"] = handler.create_access_token
            inicio = int(time.time())
            resposta = _google(g)[1]
            assert set(resposta) == {"access_token", "token_type", "user"} and resposta["token_type"] == "bearer"
            anterior = {"id": str(conta["_id"]), "email": EMAIL, "role": role}
            assert {c: v for c, v in resposta["user"].items() if c in CAMPOS_ANTERIORES} == anterior
            assert set(resposta["user"]) - CAMPOS_ANTERIORES == {"usuario"}  # nada interno exposto
            claims = jwt.decode(resposta["access_token"], chave, algorithms=["HS256"])
            validade = claims.pop("exp") - inicio
            assert claims == anterior  # o nome não entra no JWT
            assert abs(validade - 10080 * 60) <= 5
            assert jwt.get_unverified_header(resposta["access_token"]) == {"alg": "HS256", "typ": "JWT"}
            assert handler.verify_token(resposta["access_token"])["id"] == anterior["id"]
    finally:
        for m, original in originais.items():
            sys.modules.pop(m, None)
            if original is not None:
                sys.modules[m] = original
