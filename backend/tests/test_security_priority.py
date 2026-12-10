"""Testes da R08.2 (M-10, A-01, C-02) — unitários e estáticos, sem banco, sem rede e sem routers.

A-01: app.utils.password_reset é exercitado com uma coleção FALSA em memória (find_one_and_update atômico
por trava). Isso comprova a lógica de uso único e invalidação, mas não o comportamento do MongoDB real
(validação integrada pendente). As rotas e o email_service não são importados (trava do conftest):
são verificados por análise estática (AST/texto). Nenhum token, chave ou link é exibido.
"""

import ast
import importlib
import logging
import secrets
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from bson import ObjectId
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from jose import jwt

APP = Path(__file__).resolve().parents[1] / "app"
MODULES = ("app.utils.jwt_config", "app.utils.jwt_handler", "app.utils.password_reset", "app.dependencies.auth")
BASE = "https://barberflow.example"
EMAIL = "cliente@example.com"


class FakeUsers:
    """Coleção em memória; operações sob trava (atomicidade de documento único, como no MongoDB)."""

    def __init__(self, docs=()):
        self.docs = {d["_id"]: dict(d) for d in docs}
        self.lock = threading.Lock()

    @staticmethod
    def _casa(doc, filtro):
        return all(doc.get(k) == v for k, v in filtro.items())

    def find_one(self, filtro, projecao=None):
        with self.lock:
            return next((dict(d) for d in self.docs.values() if self._casa(d, filtro)), None)

    def update_one(self, filtro, upd):
        with self.lock:
            for d in self.docs.values():
                if self._casa(d, filtro):
                    d.update(upd.get("$set", {}))
                    return

    def find_one_and_update(self, filtro, upd):
        with self.lock:
            for d in self.docs.values():
                if self._casa(d, filtro):
                    antes = dict(d)
                    d.update(upd.get("$set", {}))
                    for k in upd.get("$unset", {}):
                        d.pop(k, None)
                    return antes
            return None


def _forget():
    for name in MODULES:
        sys.modules.pop(name, None)


@pytest.fixture
def ctx(monkeypatch):
    key = secrets.token_urlsafe(48)
    monkeypatch.setenv("SECRET_KEY", key)
    monkeypatch.delenv("ACCESS_TOKEN_EXPIRE_MINUTES", raising=False)
    _forget()
    pr = importlib.import_module("app.utils.password_reset")
    handler = importlib.import_module("app.utils.jwt_handler")
    auth = importlib.import_module("app.dependencies.auth")
    uid = ObjectId()
    users = FakeUsers([{"_id": uid, "email": EMAIL, "senha": "hash-antigo"}])
    enviados = []
    yield {"key": key, "pr": pr, "handler": handler, "auth": auth, "uid": uid, "users": users, "enviados": enviados,
           "enviar": lambda to, link: enviados.append((to, link)), "env": {"FRONTEND_URL": BASE}}
    _forget()


def _token_do_link(link):
    from urllib.parse import parse_qs, urlsplit
    return parse_qs(urlsplit(link).query)["token"][0]


def _redef(c, token, senha, confirmar=None, gerar=None):
    """Senha em texto = 'hash' sintético (gerar_hash identidade), salvo gerar explícito."""
    return c["pr"].redefinir_senha(token, senha, senha if confirmar is None else confirmar, c["users"],
                                   gerar or (lambda x: x))


def _solicitar(c):
    return c["pr"].solicitar_redefinicao(EMAIL, c["users"], c["enviar"], c["env"])


# ------------------------------------------------------------------ A-01: solicitação
def test_resposta_generica_igual_para_conta_existente_e_inexistente(ctx):
    r1 = _solicitar(ctx)
    r2 = ctx["pr"].solicitar_redefinicao("nao.existe@example.com", ctx["users"], ctx["enviar"], ctx["env"])
    assert r1 == r2 == {"msg": ctx["pr"].MENSAGEM_GENERICA}
    assert len(ctx["enviados"]) == 1                                   # só a conta existente recebe e-mail


def test_destinatario_e_url_do_frontend_configurada(ctx):
    _solicitar(ctx)
    (to, link), = ctx["enviados"]
    assert to == EMAIL
    assert link.startswith(f"{BASE}/reset-password?token=")
    assert ctx["pr"].verify_reset_claims(_token_do_link(link))[0] == str(ctx["uid"])


def test_email_normalizado_na_busca(ctx):
    ctx["pr"].solicitar_redefinicao("  Cliente@Example.COM ", ctx["users"], ctx["enviar"], ctx["env"])
    assert ctx["enviados"][0][0] == EMAIL


@pytest.mark.parametrize("url", ["", "http://barberflow.example", "ftp://x.example", "https://x.example/?a=1",
                                 "https://u:p@x.example", "javascript:alert(1)", "https://"])
def test_frontend_url_invalida_nao_envia_e_mantem_resposta(ctx, url):
    r = ctx["pr"].solicitar_redefinicao(EMAIL, ctx["users"], ctx["enviar"], {"FRONTEND_URL": url})
    assert r == {"msg": ctx["pr"].MENSAGEM_GENERICA}
    assert ctx["enviados"] == []
    assert ctx["pr"].CAMPO_JTI not in ctx["users"].find_one({"_id": ctx["uid"]})


def test_frontend_url_localhost_aceita_em_http(ctx):
    assert ctx["pr"].frontend_url({"FRONTEND_URL": "http://localhost:3000/"}) == "http://localhost:3000"


def test_falha_de_envio_sem_exposicao_e_resposta_generica(ctx, caplog):
    def falha(to, link):
        raise RuntimeError(f"erro com {link} e {to}")
    with caplog.at_level(logging.DEBUG):
        r = ctx["pr"].solicitar_redefinicao(EMAIL, ctx["users"], falha, ctx["env"])
    assert r == {"msg": ctx["pr"].MENSAGEM_GENERICA}
    texto = caplog.text
    assert "RuntimeError" in texto
    assert "reset-password" not in texto and EMAIL not in texto and BASE not in texto


def test_nenhum_log_com_token_ou_link_no_fluxo_normal(ctx, caplog, capsys):
    with caplog.at_level(logging.DEBUG):
        _solicitar(ctx)
    token = _token_do_link(ctx["enviados"][0][1])
    saida = capsys.readouterr()
    for texto in (caplog.text, saida.out, saida.err):
        assert token not in texto and "reset-password" not in texto


# ------------------------------------------------------------------ A-01: redefinição
def test_token_valido_troca_senha_uma_unica_vez(ctx):
    _solicitar(ctx)
    token = _token_do_link(ctx["enviados"][0][1])
    _redef(ctx, token, "hash-novo")
    doc = ctx["users"].find_one({"_id": ctx["uid"]})
    assert doc["senha"] == "hash-novo" and ctx["pr"].CAMPO_JTI not in doc
    with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):
        _redef(ctx, token, "hash-outro")
    assert ctx["users"].find_one({"_id": ctx["uid"]})["senha"] == "hash-novo"


def test_usos_concorrentes_so_um_aceito(ctx):
    _solicitar(ctx)
    token = _token_do_link(ctx["enviados"][0][1])
    ok, erros, barreira = [], [], threading.Barrier(8)

    def usar(i):
        barreira.wait()
        try:
            _redef(ctx, token, f"hash-{i}")
            ok.append(i)
        except ctx["pr"].TokenRedefinicaoInvalido:
            erros.append(i)
    th = [threading.Thread(target=usar, args=(i,)) for i in range(8)]
    for t in th:
        t.start()
    for t in th:
        t.join(10)
    assert len(ok) == 1 and len(erros) == 7
    assert ctx["users"].find_one({"_id": ctx["uid"]})["senha"] == f"hash-{ok[0]}"


def test_nova_solicitacao_invalida_token_anterior(ctx):
    _solicitar(ctx)
    _solicitar(ctx)
    antigo, novo = (_token_do_link(l) for _, l in ctx["enviados"])
    with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):
        _redef(ctx, antigo, "hash-x")
    _redef(ctx, novo, "hash-y")


def test_token_expirado_recusado(ctx):
    _solicitar(ctx)
    jti = "jti-" + secrets.token_hex(8)
    ctx["users"].update_one({"_id": ctx["uid"]}, {"$set": {ctx["pr"].CAMPO_JTI: ctx["pr"]._hash_jti(jti)}})
    vencido = jwt.encode({"user_id": str(ctx["uid"]), "type": "password_resert", "jti": jti,
                          "exp": datetime.utcnow() - timedelta(seconds=5)}, ctx["key"], algorithm="HS256")
    with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):
        _redef(ctx, vencido, "hash-x")
    assert ctx["users"].find_one({"_id": ctx["uid"]})["senha"] == "hash-antigo"


def test_token_de_acesso_e_token_sem_jti_recusados_como_redefinicao(ctx):
    _solicitar(ctx)
    acesso = ctx["handler"].create_access_token({"id": str(ctx["uid"]), "role": "cliente"})
    legado = ctx["handler"].create_reset_token(str(ctx["uid"]))          # sem jti (formato anterior)
    outra_chave = jwt.encode({"user_id": str(ctx["uid"]), "type": "password_resert", "jti": "x",
                              "exp": datetime.utcnow() + timedelta(minutes=5)}, "outra-" + secrets.token_hex(24), algorithm="HS256")
    for t in (acesso, legado, outra_chave, "", "nao-e-jwt"):
        with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):
            _redef(ctx, t, "hash-x")
    assert ctx["users"].find_one({"_id": ctx["uid"]})["senha"] == "hash-antigo"


def test_token_de_redefinicao_nao_autentica_como_acesso(ctx):
    _solicitar(ctx)
    token = _token_do_link(ctx["enviados"][0][1])
    with pytest.raises(HTTPException) as e:
        ctx["auth"].get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))
    assert e.value.status_code == 401
    acesso = ctx["handler"].create_access_token({"id": str(ctx["uid"]), "role": "cliente"})
    assert ctx["auth"].get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=acesso))["role"] == "cliente"


def test_confirmacao_divergente_recusada_sem_consumir_token(ctx):
    _solicitar(ctx)
    token = _token_do_link(ctx["enviados"][0][1])
    for nova, conf in (("senha-A1", "senha-B1"), ("senha-A1", ""), ("senha-A1", None)):
        with pytest.raises(ctx["pr"].SenhasDivergentes):
            ctx["pr"].redefinir_senha(token, nova, conf, ctx["users"], lambda x: x)
    doc = ctx["users"].find_one({"_id": ctx["uid"]})
    assert doc["senha"] == "hash-antigo" and ctx["pr"].CAMPO_JTI in doc       # token continua válido
    _redef(ctx, token, "senha-A1")


def test_hash_so_calculado_apos_token_valido_e_vigente(ctx):
    chamadas = []
    gerar = lambda x: chamadas.append(x) or "h"
    for t in ("lixo", ctx["handler"].create_access_token({"id": str(ctx["uid"]), "role": "cliente"})):
        with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):
            _redef(ctx, t, "nova-1", gerar=gerar)
    _solicitar(ctx); _solicitar(ctx)
    antigo, novo = (_token_do_link(l) for _, l in ctx["enviados"])
    with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):              # substituído: sem hash
        _redef(ctx, antigo, "nova-1", gerar=gerar)
    with pytest.raises(ctx["pr"].SenhasDivergentes):
        _redef(ctx, novo, "nova-1", "outra", gerar=gerar)
    assert chamadas == []
    _redef(ctx, novo, "nova-2", gerar=gerar)
    assert chamadas == ["nova-2"]
    with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):              # já usado: sem hash
        _redef(ctx, novo, "nova-3", gerar=gerar)
    assert chamadas == ["nova-2"]


# ------------------------------------------------------------------ estáticos
# B-09 (preexistente, ressalva G4): estudo.py não é Python válido e por isso nunca é importado
# (main.py não o registra). Exceção explícita; o teste abaixo falha se ela deixar de ser necessária.
INVALIDOS_CONHECIDOS = {"routes/estudo.py"}


def _arvore(rel):
    return ast.parse((APP / rel).read_text(encoding="utf-8"))


def _arquivos():
    return [a for a in APP.rglob("*.py") if a.relative_to(APP).as_posix() not in INVALIDOS_CONHECIDOS]


def test_excecao_b09_continua_necessaria_e_nao_registrada():
    for rel in INVALIDOS_CONHECIDOS:
        with pytest.raises(SyntaxError):
            _arvore(rel)
    assert "estudo" not in (APP / "main.py").read_text(encoding="utf-8")


def _chamadas(no):
    return [n for n in ast.walk(no) if isinstance(n, ast.Call)]


def _nome(call):
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def test_m10_arquivo_removido_e_sem_operacao_de_banco_na_importacao():
    assert not (APP / "services" / "teste.py").exists()
    ops = {"find", "find_one", "insert_one", "insert_many", "update_one", "update_many", "delete_one", "delete_many",
           "find_one_and_update", "find_one_and_delete", "replace_one", "aggregate", "count_documents",
           "expirar_agendamento", "start_session"}
    achados = []
    for arq in _arquivos():
        arv = ast.parse(arq.read_text(encoding="utf-8"))
        for st in arv.body:                                            # somente nível de módulo
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            achados += [f"{arq.relative_to(APP)}:{c.lineno}:{_nome(c)}" for c in _chamadas(st) if _nome(c) in ops]
    assert achados == []


def test_a01_sem_print_nem_token_em_resposta_nas_rotas_e_servicos():
    for rel in ("routes/auth_routes.py", "utils/email_service.py", "utils/password_reset.py"):
        arv = _arvore(rel)
        assert [c.lineno for c in _chamadas(arv) if _nome(c) == "print"] == [], rel
        texto = (APP / rel).read_text(encoding="utf-8")
        assert "debug_local_link" not in texto and "mock_mode" not in texto, rel
    es = (APP / "utils/email_service.py").read_text(encoding="utf-8")
    assert '"to": to_email' in es and "agendabarberf" not in es
    assert "frontend" not in es and "load_dotenv" not in es and "[:10]" not in es


def test_a01_rotas_usam_o_fluxo_seguro():
    arv = _arvore("routes/auth_routes.py")
    funcs = {n.name: n for n in ast.walk(arv) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert "solicitar_redefinicao" in {_nome(c) for c in _chamadas(funcs["forgot_password"])}
    assert "redefinir_senha" in {_nome(c) for c in _chamadas(funcs["reset_password"])}
    assert "hash" not in {_nome(c) for c in _chamadas(funcs["reset_password"])}   # hash só dentro do fluxo
    nomes = {_nome(c) for c in _chamadas(funcs["reset_password"])}
    assert not nomes & {"update_one", "find_one", "verify_reset_token"}   # sem atualização não atômica


def _rotas(rel):
    out = []
    for n in ast.walk(_arvore(rel)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in n.decorator_list:
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.args and isinstance(d.args[0], ast.Constant):
                    out.append((d.func.attr, d.args[0].value, n))
    return out


def test_c02_rotas_legadas_ausentes():
    for arq in (a for a in _arquivos() if a.parent.name == "routes"):
        caminhos = [p for _, p, _ in _rotas(f"routes/{arq.name}")]
        assert "/admin/chamar" not in caminhos and "/admin/finalizar" not in caminhos, arq.name


def test_c02_fluxo_transacional_preservado():
    rotas = {p: n for m, p, n in _rotas("routes/barbeiro_routes.py") if m == "post"}
    for caminho in ("/barbeiro/chamar", "/barbeiro/confirmar-presenca", "/barbeiro/finalizar"):
        assert caminho in rotas, caminho
        nomes = {_nome(c) for c in _chamadas(rotas[caminho])}
        assert {"start_session", "start_transaction"} <= nomes, caminho
