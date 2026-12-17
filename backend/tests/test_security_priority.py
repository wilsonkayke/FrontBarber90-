"""Testes da R08.2 (M-10, A-01, C-02) — unitários e estáticos, sem banco, sem rede e sem routers.

A-01: app.utils.password_reset é exercitado com uma coleção FALSA em memória (find_one_and_update atômico
por trava). Isso comprova a lógica de uso único e invalidação, mas não o comportamento do MongoDB real
(validação integrada pendente). As rotas e o email_service não são importados (trava do conftest):
são verificados por análise estática (AST/texto). Nenhum token, chave ou link é exibido.
"""

import ast
import importlib
import logging
import re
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
HASH_ESTRUTURAL = "$2b$12$" + "a" * 21 + "." + "b" * 30 + "."   # R09: estrutura bcrypt válida (sintética)


class FakeUsers:
    """Coleção em memória; operações sob trava (atomicidade de documento único, como no MongoDB)."""

    def __init__(self, docs=()):
        self.docs = {d["_id"]: dict(d) for d in docs}
        self.lock = threading.Lock()

    @staticmethod
    def _casa(doc, filtro):
        # Google Identity (D-G3): avalia também os operadores da condição atômica ($or, $type,
        # $ne, $exists, $not); igualdade simples inalterada.
        def cond(campo, c):
            presente, valor = campo in doc, doc.get(campo)
            for op, arg in c.items():
                if op == "$type" and not ((arg == "array" and isinstance(valor, list)) or (
                        arg == "string" and (isinstance(valor, str) or (
                        isinstance(valor, list) and any(isinstance(x, str) for x in valor))))):
                    return False
                if op == "$ne" and (valor == arg or (isinstance(valor, list) and arg in valor)):
                    return False
                if op == "$exists" and presente != arg:
                    return False
                if op == "$regex" and not any(isinstance(x, str) and re.search(arg.replace(r"\z", r"\Z"), x)
                                              for x in (valor if isinstance(valor, list) else [valor])):
                    return False   # R09: PCRE \z (fim absoluto) = \Z do Python; arrays casam por elemento
                if op == "$not" and cond(campo, arg):
                    return False
            return True
        for k, v in filtro.items():
            if k == "$or":
                if not any(FakeUsers._casa(doc, f) for f in v):
                    return False
            elif isinstance(v, dict) and v and all(op.startswith("$") for op in v):
                if not cond(k, v):
                    return False
            elif doc.get(k) != v:
                return False
        return True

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


# --------------------------------------------------------------- Google Identity (D-G3, efetivação)
def _conta_somente_google_com_token_anterior(ctx, **conta):
    """Simula token emitido antes da regra D-G3 para conta que é (ou passou a ser) somente Google."""
    jti = "jti-anterior-" + secrets.token_hex(8)
    doc = ctx["users"].docs[ctx["uid"]]
    doc.pop("senha", None)
    doc.update(conta)
    doc[ctx["pr"].CAMPO_JTI] = ctx["pr"]._hash_jti(jti)
    return ctx["handler"].create_reset_token(str(ctx["uid"]), jti)


@pytest.mark.parametrize("conta", [
    {"google_auth": True},
    {"google_sub": "sub-sintetico-1"},
    {"google_auth": True, "google_sub": "sub-sintetico-1", "senha": ""},
    {"google_auth": True, "senha": None},
    {"google_auth": True, "senha": ["hash-em-array"]},
])
def test_dg3_token_anterior_de_conta_somente_google_recusado_sem_criar_senha(ctx, conta):
    token = _conta_somente_google_com_token_anterior(ctx, **conta)
    antes = dict(ctx["users"].docs[ctx["uid"]])
    hashes = []
    with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):
        _redef(ctx, token, "NovaSenha#123", gerar=lambda s: hashes.append(s) or "hash-novo")
    assert ctx["users"].docs[ctx["uid"]] == antes and hashes == []     # nada gravado, hash nem calculado


def test_dg3_conta_que_vira_somente_google_durante_a_redefinicao_e_recusada_atomicamente(ctx):
    doc = ctx["users"].docs[ctx["uid"]]
    doc.update(google_auth=True, google_sub="sub-sintetico-1", senha=HASH_ESTRUTURAL)   # credencial reconhecida
    _solicitar(ctx)
    token = _token_do_link(ctx["enviados"][0][1])

    def concorrente(senha):   # entre a pré-verificação e a troca atômica, a senha deixa de existir
        doc.pop("senha")
        return "hash-novo"
    with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):
        _redef(ctx, token, "NovaSenha#123", gerar=concorrente)
    assert "senha" not in doc and doc[ctx["pr"].CAMPO_JTI]           # nenhuma senha criada


def test_dg3_conta_google_com_senha_valida_mantem_recuperacao_e_uso_unico(ctx):
    doc = ctx["users"].docs[ctx["uid"]]
    doc.update(google_auth=True, google_sub="sub-sintetico-1", senha=HASH_ESTRUTURAL)
    assert _solicitar(ctx) == {"msg": ctx["pr"].MENSAGEM_GENERICA} and len(ctx["enviados"]) == 1
    token = _token_do_link(ctx["enviados"][0][1])
    _redef(ctx, token, "NovaSenha#123")
    assert doc["senha"] == "NovaSenha#123" and ctx["pr"].CAMPO_JTI not in doc
    with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):
        _redef(ctx, token, "OutraSenha#456")
    assert doc["senha"] == "NovaSenha#123"


@pytest.mark.parametrize("doc", [
    {}, {"senha": "h"}, {"senha": ""}, {"senha": None}, {"senha": ["h"]}, {"google_auth": True},
    {"google_auth": True, "senha": "h"}, {"google_auth": False}, {"google_sub": "s"}, {"google_sub": None},
    {"google_sub": "s", "senha": "h"}, {"google_auth": "true"}, {"google_auth": True, "senha": ""},
    {"google_auth": True, "senha": HASH_ESTRUTURAL}, {"google_sub": "s", "senha": HASH_ESTRUTURAL},
    {"google_auth": True, "senha": [HASH_ESTRUTURAL]}, {"google_auth": True, "senha": HASH_ESTRUTURAL + "\n"},
])
def test_dg3_condicao_atomica_equivale_a_regra_da_solicitacao(ctx, doc):
    assert ctx["pr"].somente_google(doc) is (not FakeUsers._casa(doc, ctx["pr"].FILTRO_PODE_REDEFINIR))


# --------------------------------------------------------------- R09: credencial reconhecida (estrutura bcrypt)
def _passlib_reconhece(texto):
    """Referência independente: o Passlib aceita a estrutura sem erro e sem correção (sem executar bcrypt)."""
    import warnings

    from passlib.handlers.bcrypt import bcrypt as h
    if not isinstance(texto, str):
        return False
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")                   # preenchimento corrigido = estrutura inválida
            r = h.from_string(texto)
    except Exception:  # noqa: BLE001
        return False
    return r.checksum is not None and r.ident in ("$2a$", "$2b$", "$2y$")   # sem checksum = configuração


def _sal_chk(hash_):
    return hash_[:7], hash_[7:29], hash_[29:]


INVALIDAS_R09 = [
    None, "", " ", [], [HASH_ESTRUTURAL], {"h": HASH_ESTRUTURAL}, 5, HASH_ESTRUTURAL.encode(),
    "texto-que-nao-e-hash", "hash-valido", "h",
    "$2x$" + HASH_ESTRUTURAL[4:], "$2$" + HASH_ESTRUTURAL[4:], "$2c$" + HASH_ESTRUTURAL[4:], "$3b$" + HASH_ESTRUTURAL[4:],
    "$2B$" + HASH_ESTRUTURAL[4:], "2b$" + HASH_ESTRUTURAL[4:],
    *["$2b$" + c + HASH_ESTRUTURAL[6:] for c in ("00", "03", "32", "99", "1a", "-4", "4$", "0x")],
    "$2b$4$" + HASH_ESTRUTURAL[7:], "$2b$004$" + HASH_ESTRUTURAL[7:],
    HASH_ESTRUTURAL[:-1], HASH_ESTRUTURAL + "a", HASH_ESTRUTURAL[:29],
    HASH_ESTRUTURAL[:10] + "+" + HASH_ESTRUTURAL[11:], HASH_ESTRUTURAL[:40] + "-" + HASH_ESTRUTURAL[41:],
    HASH_ESTRUTURAL[:40] + "é" + HASH_ESTRUTURAL[41:], HASH_ESTRUTURAL[:40] + "\x00" + HASH_ESTRUTURAL[41:],
    HASH_ESTRUTURAL + "\n", HASH_ESTRUTURAL + " ", " " + HASH_ESTRUTURAL, "\n" + HASH_ESTRUTURAL,
    HASH_ESTRUTURAL[:28] + "b" + HASH_ESTRUTURAL[29:],      # salt com bits de preenchimento não zerados
    HASH_ESTRUTURAL[:-1] + "b",                              # checksum com bits de preenchimento não zerados
    HASH_ESTRUTURAL.replace("$12$", "$12$$"), HASH_ESTRUTURAL.replace("$", "\\$"),
]


@pytest.mark.parametrize("senha", INVALIDAS_R09)
def test_r09_estrutura_invalida_nao_e_credencial(ctx, senha):
    assert ctx["pr"].credencial_reconhecida(senha) is False
    assert _passlib_reconhece(senha) is False
    doc = {"google_auth": True, "senha": senha}
    assert ctx["pr"].somente_google(doc) is True
    assert FakeUsers._casa(doc, ctx["pr"].FILTRO_PODE_REDEFINIR) is False


def test_r09_hashes_gerados_pelo_mecanismo_existente_sao_reconhecidos(ctx):
    from app.utils.security import pwd_context
    handler = pwd_context.handler("bcrypt")                                     # o mesmo handler do contexto
    gerados = [pwd_context.hash("Senha#R09")]                                   # custo padrão (12)
    gerados += [handler.using(rounds=4).hash(secrets.token_hex(8)) for _ in range(150)]
    gerados += [handler.using(rounds=4, ident=i).hash("x") for i in ("2a", "2y", "2b")]
    gerados += ["$2b$31$" + gerados[1][7:], "$2b$04$" + gerados[1][7:]]           # limites de custo: só estrutura
    assert gerados[0].startswith("$2b$12$")
    for h in gerados:
        assert ctx["pr"].credencial_reconhecida(h) and _passlib_reconhece(h), h[:7]
        doc = {"google_sub": "s", "senha": h}
        assert ctx["pr"].somente_google(doc) is False and FakeUsers._casa(doc, ctx["pr"].FILTRO_PODE_REDEFINIR)


def test_r09_reconhecimento_equivale_ao_passlib_em_mutacoes_estruturais(ctx):
    import random
    rnd = random.Random(20261217)
    alfabeto = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789$+-=_ \n2xyabc"
    base = HASH_ESTRUTURAL
    for _ in range(4000):
        s = list(base)
        for _ in range(rnd.randint(1, 3)):
            op = rnd.random()
            pos = rnd.randrange(len(s) + 1)
            if op < 0.6 and pos < len(s):
                s[pos] = rnd.choice(alfabeto)
            elif op < 0.8:
                s.insert(pos, rnd.choice(alfabeto))
            elif s and pos < len(s):
                del s[pos]
        texto = "".join(s)
        assert ctx["pr"].credencial_reconhecida(texto) is _passlib_reconhece(texto), repr(texto)
        doc = {"google_auth": True, "senha": texto}
        assert ctx["pr"].somente_google(doc) is (not FakeUsers._casa(doc, ctx["pr"].FILTRO_PODE_REDEFINIR)), repr(texto)


def test_r09_filtro_atomico_usa_a_mesma_estrutura_ancorada_no_fim_absoluto(ctx):
    pr = ctx["pr"]
    ramo = pr.FILTRO_PODE_REDEFINIR["$or"][0]["senha"]
    assert ramo == {"$type": "string", "$regex": pr.BCRYPT_REGEX_MONGO, "$not": {"$type": "array"}}
    assert pr.BCRYPT_REGEX_MONGO.startswith("^") and pr.BCRYPT_REGEX_MONGO.endswith(r"\z")
    assert pr.BCRYPT_REGEX_MONGO == "^" + pr._BCRYPT_RE.pattern + r"\z" and not pr._BCRYPT_RE.pattern.endswith("$")


def test_r09_solicitacao_para_conta_google_com_texto_nao_bcrypt_nao_gera_token(ctx):
    doc = ctx["users"].docs[ctx["uid"]]
    doc.update(google_auth=True, senha="texto-que-nao-e-hash")
    antes = dict(doc)
    assert _solicitar(ctx) == {"msg": ctx["pr"].MENSAGEM_GENERICA}
    assert ctx["enviados"] == [] and doc == antes                   # sem envio e sem jti gravado


@pytest.mark.parametrize("senha", ["texto-que-nao-e-hash", HASH_ESTRUTURAL[:-1], "$2x$" + HASH_ESTRUTURAL[4:]])
def test_r09_token_anterior_de_conta_google_com_texto_nao_bcrypt_recusado(ctx, senha):
    token = _conta_somente_google_com_token_anterior(ctx, google_auth=True, senha=senha)
    antes = dict(ctx["users"].docs[ctx["uid"]])
    hashes = []
    with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):
        _redef(ctx, token, "NovaSenha#123", gerar=lambda s: hashes.append(s) or HASH_ESTRUTURAL)
    assert ctx["users"].docs[ctx["uid"]] == antes and hashes == []


def test_r09_hash_valido_alterado_para_invalido_durante_a_redefinicao_e_recusado(ctx):
    doc = ctx["users"].docs[ctx["uid"]]
    doc.update(google_auth=True, google_sub="sub-sintetico-1", senha=HASH_ESTRUTURAL)
    _solicitar(ctx)
    token = _token_do_link(ctx["enviados"][0][1])

    def concorrente(senha):   # entre a pré-verificação e a troca atômica, a credencial deixa de ser reconhecida
        doc["senha"] = "texto-que-nao-e-hash"
        return HASH_ESTRUTURAL
    with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):
        _redef(ctx, token, "NovaSenha#123", gerar=concorrente)
    assert doc["senha"] == "texto-que-nao-e-hash" and doc[ctx["pr"].CAMPO_JTI]


def test_r09_conta_google_com_hash_valido_redefine_uma_unica_vez(ctx):
    doc = ctx["users"].docs[ctx["uid"]]
    doc.update(google_auth=True, google_sub="sub-sintetico-1", senha=HASH_ESTRUTURAL)
    _solicitar(ctx)
    token = _token_do_link(ctx["enviados"][0][1])
    novo = "$2b$12$" + "c" * 21 + "O" + "d" * 30 + "6"
    _redef(ctx, token, "NovaSenha#123", gerar=lambda s: novo)
    assert doc["senha"] == novo and ctx["pr"].CAMPO_JTI not in doc
    with pytest.raises(ctx["pr"].TokenRedefinicaoInvalido):
        _redef(ctx, token, "Outra#456", gerar=lambda s: HASH_ESTRUTURAL)
    assert doc["senha"] == novo


@pytest.mark.parametrize("senha", ["hash-antigo", "texto-que-nao-e-hash", "", None, HASH_ESTRUTURAL])
def test_r09_recuperacao_convencional_preservada_para_qualquer_senha(ctx, senha):
    doc = ctx["users"].docs[ctx["uid"]]                              # sem google_auth / google_sub
    doc["senha"] = senha
    _solicitar(ctx)
    assert len(ctx["enviados"]) == 1
    _redef(ctx, _token_do_link(ctx["enviados"][0][1]), "NovaSenha#123", gerar=lambda s: HASH_ESTRUTURAL)
    assert doc["senha"] == HASH_ESTRUTURAL and ctx["pr"].CAMPO_JTI not in doc
