"""Testes da R08.2.4 — respostas 422 sem valores recebidos (tratador global de RequestValidationError).

Um app FastAPI mínimo, montado aqui com os schemas REAIS (app.schemas.client_schema) e o tratador REAL
(app.utils.validation_errors), é chamado em memória pela interface ASGI (endpoints async, sem event loop): sem rede, sem banco, sem routers e sem
importar app.main (o registro em app.main é verificado por análise estática). Nenhum valor sensível é exibido.
"""

import ast
import json
import logging
import secrets
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, field_validator

from app.schemas.client_schema import ClientCreate, ClientLogin, ResetPasswordRequest
from app.utils.validation_errors import MENSAGEM_GENERICA, sanitizar_erros, tratar_erro_validacao

APP_DIR = Path(__file__).resolve().parents[1] / "app"


class ModeloComMensagemInsegura(BaseModel):
    codigo: str

    @field_validator("codigo")
    @classmethod
    def ecoa(cls, v):
        raise ValueError(f"o valor {v} nao e aceito")


def _app():
    app = FastAPI()
    app.add_exception_handler(RequestValidationError, tratar_erro_validacao)

    @app.post("/reset")
    async def reset(dados: ResetPasswordRequest):
        return {"ok": True}

    @app.post("/cadastro")
    async def cadastro(dados: ClientCreate):
        return {"ok": True, "usuario": dados.usuario}

    @app.post("/login")
    async def login(dados: ClientLogin):
        return {"ok": True}

    @app.post("/inseguro")
    async def inseguro(dados: ModeloComMensagemInsegura):
        return {"ok": True}

    return app


APP = _app()


def chamar(caminho, corpo):
    """Requisição POST em memória (ASGI). Devolve (status, texto do corpo)."""
    dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()
    enviado, resposta = [False], {"status": None, "corpo": b""}

    async def receive():
        if not enviado[0]:
            enviado[0] = True
            return {"type": "http.request", "body": dados, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(msg):
        if msg["type"] == "http.response.start":
            resposta["status"] = msg["status"]
        elif msg["type"] == "http.response.body":
            resposta["corpo"] += msg.get("body", b"")

    escopo = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
              "path": caminho, "raw_path": caminho.encode(), "query_string": b"", "root_path": "",
              "headers": [(b"content-type", b"application/json")], "client": ("127.0.0.1", 1), "server": ("t", 80)}
    _executar(APP(escopo, receive, send))
    return resposta["status"], resposta["corpo"].decode()


def _executar(corrotina):
    """Conduz a corrotina sem event loop (o conftest bloqueia o socketpair do asyncio no Windows). Todas as esperas
    deste app de teste terminam de imediato (endpoints async, receive/send locais); qualquer suspensão real falha."""
    try:
        while True:
            pendente = corrotina.send(None)
            if pendente is not None:
                corrotina.close()
                raise RuntimeError(f"suspensao inesperada: {pendente!r}")
    except StopIteration:
        return


def _segredo(prefixo):
    return f"{prefixo}-{secrets.token_hex(8)}"


def _estrutura_segura(status, texto):
    assert status == 422
    dados = json.loads(texto)
    assert list(dados) == ["detail"] and isinstance(dados["detail"], list) and dados["detail"]
    for erro in dados["detail"]:
        assert set(erro) == {"loc", "msg", "type"}
        assert isinstance(erro["loc"], list) and isinstance(erro["msg"], str) and isinstance(erro["type"], str)
    return dados["detail"]


def test_reset_senhas_divergentes_sem_expor_senhas_nem_token():
    token, nova, conf = _segredo("tok"), _segredo("Nova"), _segredo("Conf")
    status, texto = chamar("/reset", {"token": token, "nova_senha": nova, "confirmar_senha": conf})
    detalhe = _estrutura_segura(status, texto)
    for valor in (token, nova, conf):
        assert valor not in texto
    assert detalhe[0]["loc"] == ["body", "confirmar_senha"]
    assert "As senhas não coincidem" in detalhe[0]["msg"]          # mensagem útil preservada
    assert '"input"' not in texto and '"ctx"' not in texto and '"url"' not in texto


def test_reset_sem_campo_nao_expoe_token():
    token = _segredo("tok")
    status, texto = chamar("/reset", {"token": token, "nova_senha": _segredo("Nova")})
    _estrutura_segura(status, texto)
    assert token not in texto


def test_cadastro_sem_expor_credenciais():
    senha, conf, email = _segredo("Senha"), _segredo("Conf"), "nao-e-email-" + secrets.token_hex(4)
    status, texto = chamar("/cadastro", {"usuario": "u", "email": email, "senha": senha, "confirmar_senha": conf})
    detalhe = _estrutura_segura(status, texto)
    for valor in (senha, conf, email):
        assert valor not in texto
    assert {tuple(e["loc"]) for e in detalhe} >= {("body", "email"), ("body", "confirmar_senha")}


def test_login_invalido_sem_expor_senha():
    senha = _segredo("Senha")
    status, texto = chamar("/login", {"email": "invalido-" + secrets.token_hex(4), "senha": senha})
    _estrutura_segura(status, texto)
    assert senha not in texto
    status, texto = chamar("/login", {"email": "a@example.com", "senha": 12345})       # tipo errado
    _estrutura_segura(status, texto)
    assert "12345" not in texto


def test_mensagem_personalizada_que_ecoa_valor_e_substituida():
    valor = _segredo("Segredo")
    status, texto = chamar("/inseguro", {"codigo": valor})
    detalhe = _estrutura_segura(status, texto)
    assert valor not in texto
    assert detalhe[0]["msg"] == MENSAGEM_GENERICA


def test_json_malformado_nao_ecoa_corpo():
    senha = _segredo("Senha")
    status, texto = chamar("/login", ('{"email": "a@example.com", "senha": "' + senha + '"').encode())
    _estrutura_segura(status, texto)
    assert senha not in texto


def test_requisicoes_validas_preservadas():
    s = _segredo("Senha")
    assert chamar("/reset", {"token": "t", "nova_senha": s, "confirmar_senha": s}) == (200, '{"ok":true}')
    status, texto = chamar("/cadastro", {"usuario": "u", "email": "a@example.com", "senha": s, "confirmar_senha": s})
    assert (status, json.loads(texto)) == (200, {"ok": True, "usuario": "u"})
    assert chamar("/login", {"email": "a@example.com", "senha": s})[0] == 200


def test_nada_registrado_em_log(caplog, capsys):
    valores = [_segredo("Nova"), _segredo("Conf"), _segredo("tok")]
    with caplog.at_level(logging.DEBUG):
        chamar("/reset", {"token": valores[2], "nova_senha": valores[0], "confirmar_senha": valores[1]})
    saida = capsys.readouterr()
    for texto in (caplog.text, saida.out, saida.err):
        for v in valores:
            assert v not in texto


def test_sanitizar_erros_direto():
    erros = [{"loc": ("body", "x"), "msg": "Value error, segredo-abc", "type": "value_error", "input": "segredo-abc",
              "ctx": {"error": "segredo-abc"}, "url": "https://errors.pydantic.dev"}]
    assert sanitizar_erros(erros) == [{"loc": ["body", "x"], "msg": MENSAGEM_GENERICA, "type": "value_error"}]
    assert sanitizar_erros([{"loc": ("body",), "msg": "Field required", "type": "missing", "input": {}}]) == \
        [{"loc": ["body"], "msg": "Field required", "type": "missing"}]


def test_tratador_registrado_em_main_e_sem_log():
    arv = ast.parse((APP_DIR / "main.py").read_text(encoding="utf-8"))
    reg = [c for c in ast.walk(arv) if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "add_exception_handler"]
    assert [[getattr(a, "id", None) for a in c.args] for c in reg] == [["RequestValidationError", "tratar_erro_validacao"]]
    mod = (APP_DIR / "utils" / "validation_errors.py").read_text(encoding="utf-8")
    assert "logging" not in mod and "print(" not in mod
