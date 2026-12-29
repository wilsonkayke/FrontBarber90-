"""DEP-DEMO-02: OB-14 (campos internos nas respostas de clientes), OB-15 (recuperação de senha sem
bloquear o servidor nem distinguir contas) e runtime Python único.

As rotas são extraídas por AST (app.routes não pode ser importado nos testes) e usam as funções de
app.utils que o próprio arquivo de rotas importa. Nenhum banco, rede ou e-mail real.
"""
import ast
import importlib
import logging
import re
import secrets
import threading
import time
import types
from pathlib import Path

import pytest
from bson import ObjectId
from fastapi import Depends, HTTPException, Request

BACKEND = Path(__file__).resolve().parents[1]
ROTAS = BACKEND / "app" / "routes"
EMAIL = "cliente@example.com"
INTERNOS = {"senha", "google_sub", "google_auth", "reset_senha_jti_hash", "email_normalizado_a02", "campo_futuro"}
PUBLICOS = {"_id", "usuario", "email", "role", "status", "created_at"}


def _arvore(nome):
    return ast.parse((ROTAS / nome).read_text(encoding="utf-8"))


def _importados(arvore, modulos):
    """Funções de app.utils com os nomes que o arquivo de rotas lhes dá."""
    nomes = {}
    for no in arvore.body:
        if isinstance(no, ast.ImportFrom) and no.module in modulos:
            modulo = importlib.import_module(no.module)
            nomes.update({a.asname or a.name: getattr(modulo, a.name) for a in no.names})
    return nomes


def _rotas(nome, funcoes, globais, modulos):
    arvore = _arvore(nome)
    corpo = [n for n in arvore.body if getattr(n, "name", None) in funcoes]
    assert {n.name for n in corpo} == set(funcoes)
    for no in corpo:
        no.decorator_list = []
    g = {**_importados(arvore, modulos), **globais}
    exec(compile(ast.Module(body=corpo, type_ignores=[]), nome, "exec"), g)
    return types.SimpleNamespace(**{f: g[f] for f in funcoes})


# --------------------------------------------------------------------------- OB-14
class ClientesSemProjecao:
    """Pior caso: devolve o documento inteiro, qualquer que seja a projeção pedida."""

    def __init__(self, docs):
        self.docs = docs

    def find(self, *a, **k):
        return [dict(d) for d in self.docs]

    def find_one(self, filtro, *a, **k):
        return next((dict(d) for d in self.docs if d["_id"] == filtro["_id"]), None)


@pytest.fixture
def clientes():
    completo = {"_id": ObjectId(), "usuario": "Ana", "email": EMAIL, "role": "cliente", "status": "ativo",
                "created_at": "2026-01-01", **{c: "SEGREDO" for c in INTERNOS}}
    legado = {"_id": ObjectId(), "usuario": "Bia", "email": "bia@example.com", "google_sub": "SEGREDO"}
    rotas = _rotas("client_routes.py", ["listar_clientes", "buscar_cliente"],
                   {"HTTPException": HTTPException, "Depends": Depends, "ObjectId": ObjectId, "get_admin": None,
                    "get_current_user": None, "clientes_collection": ClientesSemProjecao([completo, legado])},
                   {"app.utils.cliente_publico"})
    return types.SimpleNamespace(rotas=rotas, completo=completo, legado=legado)


@pytest.mark.parametrize("papel", ["proprio", "admin"])
def test_ob14_perfil_so_devolve_campos_permitidos(clientes, papel):
    cid = str(clientes.completo["_id"])
    logado = {"id": cid, "role": "cliente"} if papel == "proprio" else {"id": "outro", "role": "admin"}
    resposta = clientes.rotas.buscar_cliente(cid, logado)
    assert set(resposta) == PUBLICOS and "SEGREDO" not in str(resposta)
    assert resposta["_id"] == cid and (resposta["usuario"], resposta["email"]) == ("Ana", EMAIL)


def test_ob14_lista_do_admin_so_devolve_campos_permitidos(clientes):
    resposta = clientes.rotas.listar_clientes({"role": "admin"})
    assert [set(c) for c in resposta] == [PUBLICOS, {"_id", "usuario", "email"}]   # legado: sem campos inventados
    assert "SEGREDO" not in str(resposta) and all(isinstance(c["_id"], str) for c in resposta)


def test_ob14_permissoes_e_erros_preservados(clientes):
    cid = str(clientes.completo["_id"])
    for alvo, logado, codigo in ((cid, {"id": str(clientes.legado["_id"]), "role": "cliente"}, 403),
                                 (cid, {"id": "x", "role": "barbeiro"}, 403),
                                 (str(ObjectId()), {"id": "x", "role": "admin"}, 404),
                                 ("invalido", {"id": "x", "role": "admin"}, 400)):
        with pytest.raises(HTTPException) as erro:
            clientes.rotas.buscar_cliente(alvo, logado)
        assert erro.value.status_code == codigo


def test_ob14_banco_so_entrega_os_campos_permitidos():
    """A projeção também é uma lista de permitidos: os campos internos nem saem do banco."""
    funcoes = {n.name: n for n in _arvore("client_routes.py").body if isinstance(n, ast.FunctionDef)}
    for nome in ("listar_clientes", "buscar_cliente"):
        consultas = [c for c in ast.walk(funcoes[nome]) if isinstance(c, ast.Call)
                     and ast.unparse(c.func).startswith("clientes_collection.find")]
        assert [ast.unparse(c.args[1]) for c in consultas] == ["PROJECAO_PUBLICA"]
    publico = importlib.import_module("app.utils.cliente_publico")
    assert publico.PROJECAO_PUBLICA == {c: 1 for c in PUBLICOS}


# --------------------------------------------------------------------------- OB-15
class Usuarios:
    def __init__(self, travar=None, erro=None):
        self.doc = {"_id": ObjectId(), "email": EMAIL, "senha": "hash"}
        self.travar, self.erro, self.consultas = travar, erro, 0

    def find_one(self, filtro, *a):
        self.consultas += 1
        if self.travar is not None:
            self.travar.wait(3)
        if self.erro is not None:
            raise self.erro
        return dict(self.doc) if filtro["email"] == self.doc["email"] else None

    def update_one(self, filtro, mudanca):
        self.doc.update(mudanca["$set"])


@pytest.fixture
def pr(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", secrets.token_urlsafe(48))
    monkeypatch.setenv("FRONTEND_URL", "https://barberflow.example")
    return importlib.import_module("app.utils.password_reset")


def _executar(corrotina):
    """Conduz a rota sem event loop (o conftest bloqueia o socketpair do asyncio no Windows). O tempo gasto
    aqui é o tempo em que a rota ocuparia a thread do event loop."""
    try:
        corrotina.send(None)
    except StopIteration as fim:
        return fim.value
    raise AssertionError("a rota esperou algo inesperado")


def _rota_recuperacao(usuarios, enviar, permitido=True):
    async def recuperacao(request, email):
        return permitido
    schema = importlib.import_module("app.schemas.client_schema")
    rota = _rotas("auth_routes.py", ["forgot_password"],
                  {"Request": Request, "ForgotPasswordRequest": schema.ForgotPasswordRequest, "send_reset_email": enviar,
                   "protecao": types.SimpleNamespace(recuperacao=recuperacao), "users_collection": usuarios},
                  {"app.utils.password_reset"}).forgot_password
    return lambda email: rota(schema.ForgotPasswordRequest(email=email), None)


def _esperar(condicao, prazo=5):
    fim = time.monotonic() + prazo
    while not condicao() and time.monotonic() < fim:
        time.sleep(0.005)
    assert condicao()


def test_ob15_envio_lento_nao_bloqueia_o_servidor(pr):
    liberar, enviados = threading.Event(), []

    def enviar(destino, link):
        liberar.wait(3)
        enviados.append(destino)

    try:
        inicio = time.monotonic()
        resposta = _executar(_rota_recuperacao(Usuarios(), enviar)(EMAIL))
        assert resposta == {"msg": pr.MENSAGEM_GENERICA}
        assert time.monotonic() - inicio < 1 and enviados == []    # a rota liberou a thread antes do envio
    finally:
        liberar.set()
    _esperar(lambda: enviados == [EMAIL])                          # e o envio acontece depois


@pytest.mark.parametrize("email", [EMAIL, "nao.existe@example.com"])
def test_ob15_resposta_nao_espera_sequer_a_consulta_da_conta(pr, email):
    """Sem depender de medir tempo: a resposta sai com a consulta ainda retida, exista ou não a conta."""
    liberar = threading.Event()
    usuarios = Usuarios(travar=liberar)
    inicio = time.monotonic()
    try:
        resposta = _executar(_rota_recuperacao(usuarios, lambda *a: None)(email))
        assert resposta == {"msg": pr.MENSAGEM_GENERICA} and time.monotonic() - inicio < 1
        assert "reset_senha_jti_hash" not in usuarios.doc
    finally:
        liberar.set()
    _esperar(lambda: usuarios.consultas == 1)


def test_ob15_limite_do_email_esgotado_nao_agenda_nada(pr):
    usuarios = Usuarios()
    resposta = _executar(_rota_recuperacao(usuarios, lambda *a: None, permitido=False)(EMAIL))
    time.sleep(0.1)
    assert resposta == {"msg": pr.MENSAGEM_GENERICA} and usuarios.consultas == 0


def test_ob15_falha_em_segundo_plano_mesma_resposta_e_log_sem_dados(pr, caplog):
    with caplog.at_level(logging.DEBUG):
        resposta = pr.agendar_redefinicao(EMAIL, Usuarios(erro=RuntimeError(f"mongodb://host {EMAIL}")), None)
        _esperar(lambda: "RuntimeError" in caplog.text)
    assert resposta == {"msg": pr.MENSAGEM_GENERICA}
    assert EMAIL not in caplog.text and "mongodb" not in caplog.text


def test_ob15_fila_limitada_descarta_o_excesso_e_se_recupera(pr, caplog):
    liberar = threading.Event()
    usuarios = Usuarios(travar=liberar)
    try:
        with caplog.at_level(logging.WARNING):
            respostas = [pr.agendar_redefinicao(EMAIL, usuarios, lambda *a: None) for _ in range(pr.MAX_PENDENTES + 5)]
        assert all(r == {"msg": pr.MENSAGEM_GENERICA} for r in respostas)
        assert len([r for r in caplog.records if "fila" in r.getMessage()]) == 5 and EMAIL not in caplog.text
    finally:
        liberar.set()
    _esperar(lambda: usuarios.consultas == pr.MAX_PENDENTES)

    def aceita_de_novo():
        antes = usuarios.consultas
        pr.agendar_redefinicao(EMAIL, usuarios, lambda *a: None)
        time.sleep(0.05)
        return usuarios.consultas > antes
    _esperar(aceita_de_novo)


# --------------------------------------------------------------------------- runtime
def test_runtime_python_unico_exato_e_compativel():
    raiz = BACKEND.parent
    versao = (raiz / ".python-version").read_text(encoding="ascii").strip()
    assert re.fullmatch(r"3\.12\.\d+", versao)
    assert not (BACKEND / "runtime.txt").exists() and not (BACKEND / ".python-version").exists()
