"""INF-16: comportamento com FastAPI 0.137.2 e Starlette 1.3.1 (decisões D4 e D7).

Apps FastAPI mínimos, chamados em memória pela interface ASGI e conduzidos sem event loop (mesmo método de
test_validation_errors.py): sem rede, sem banco, sem routers reais e sem importar app.main. Usa as funções reais
de app.dependencies.auth, o tratador real de app.utils.validation_errors e a configuração de CORS e lifespan lida
do app/main.py por análise estática. Chave e tokens são sintéticos.
"""

import ast
import importlib
import json
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi import APIRouter, Depends, FastAPI, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.utils.validation_errors import tratar_erro_validacao

MAIN = Path(__file__).resolve().parents[1] / "app" / "main.py"
MODULES = ("app.utils.jwt_config", "app.utils.jwt_handler", "app.dependencies.auth")
_AUSENTE = object()
SERVIDOR = ("servidor.local", 8001)


# --- condução ASGI sem event loop --------------------------------------------------------

def _executar(corrotina):
    try:
        while True:
            if corrotina.send(None) is not None:
                corrotina.close()
                raise RuntimeError("suspensão inesperada")
    except StopIteration:
        return


def http(app, metodo, caminho, headers=(), corpo=b""):
    enviado, r = [False], {"status": None, "headers": [], "corpo": b""}

    async def receive():
        if not enviado[0]:
            enviado[0] = True
            return {"type": "http.request", "body": corpo, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(m):
        if m["type"] == "http.response.start":
            r["status"] = m["status"]
            r["headers"] = [(k.decode().lower(), v.decode()) for k, v in m.get("headers", [])]
        elif m["type"] == "http.response.body":
            r["corpo"] += m.get("body", b"")

    escopo = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": metodo, "scheme": "http",
              "path": caminho, "raw_path": caminho.encode(), "query_string": b"", "root_path": "",
              "headers": [(k.encode(), v.encode()) for k, v in headers], "client": ("127.0.0.1", 1),
              "server": SERVIDOR}
    _executar(app(escopo, receive, send))
    return r["status"], dict(r["headers"]), r["corpo"].decode()


# --- carregamento dos módulos JWT com chave sintética ------------------------------------

@pytest.fixture
def auth_real(monkeypatch):
    salvos = {n: sys.modules.get(n, _AUSENTE) for n in MODULES}
    pais = {}
    for n in MODULES:
        pai, _, attr = n.rpartition(".")
        if pai in sys.modules:
            pais[(pai, attr)] = getattr(sys.modules[pai], attr, _AUSENTE)
    monkeypatch.setenv("SECRET_KEY", secrets.token_urlsafe(48))
    monkeypatch.delenv("ACCESS_TOKEN_EXPIRE_MINUTES", raising=False)
    for n in MODULES:
        sys.modules.pop(n, None)
    yield importlib.import_module("app.utils.jwt_handler"), importlib.import_module("app.dependencies.auth")
    for n, m in salvos.items():
        if m is _AUSENTE:
            sys.modules.pop(n, None)
        else:
            sys.modules[n] = m
    for (pai, attr), v in pais.items():
        mod_pai = sys.modules.get(pai)
        if mod_pai is None:
            continue
        if v is _AUSENTE:
            if hasattr(mod_pai, attr):
                delattr(mod_pai, attr)
        else:
            setattr(mod_pai, attr, v)


def _app_auth(auth):
    """As dependências reais são síncronas (rodariam no threadpool); aqui são compostas num endpoint async
    que usa o HTTPBearer real (auth.security) e chama get_current_user/get_admin/get_barbeiro reais."""
    app = FastAPI()

    @app.get("/admin")
    async def admin(cred=Depends(auth.security)):
        auth.get_admin(auth.get_current_user(cred))
        return {"ok": True}

    @app.get("/barbeiro")
    async def barbeiro(cred=Depends(auth.security)):
        auth.get_barbeiro(auth.get_current_user(cred))
        return {"ok": True}

    return app


# --- D4: 401 sem credenciais, 403 sem permissão --------------------------------------------

@pytest.mark.parametrize("headers", [
    pytest.param([], id="sem-authorization"),
    pytest.param([("authorization", "Basic abc")], id="esquema-basic"),
    pytest.param([("authorization", "Bearer ")], id="bearer-vazio"),
])
def test_sem_credenciais_bearer_responde_401_com_www_authenticate(auth_real, headers):
    _, auth = auth_real
    status, cab, _ = http(_app_auth(auth), "GET", "/admin", headers)
    assert status == 401
    assert cab.get("www-authenticate") == "Bearer"


def test_token_invalido_continua_401(auth_real):
    _, auth = auth_real
    status, _, corpo = http(_app_auth(auth), "GET", "/admin", [("authorization", "Bearer abc.def.ghi")])
    assert status == 401
    assert json.loads(corpo) == {"detail": "Token inválido"}


@pytest.mark.parametrize("rota,perfil", [("/admin", "cliente"), ("/admin", "barbeiro"), ("/barbeiro", "cliente"),
                                         ("/barbeiro", "admin")])
def test_autenticado_sem_permissao_continua_403(auth_real, rota, perfil):
    handler, auth = auth_real
    token = handler.create_access_token({"id": "64b7f0c2a1b2c3d4e5f60718", "role": perfil})
    status, _, _ = http(_app_auth(auth), "GET", rota, [("authorization", f"Bearer {token}")])
    assert status == 403


@pytest.mark.parametrize("rota,perfil", [("/admin", "admin"), ("/barbeiro", "barbeiro")])
def test_autenticado_com_permissao_continua_200(auth_real, rota, perfil):
    handler, auth = auth_real
    token = handler.create_access_token({"id": "64b7f0c2a1b2c3d4e5f60718", "role": perfil})
    status, _, _ = http(_app_auth(auth), "GET", rota, [("authorization", f"Bearer {token}")])
    assert status == 200


# --- Host malformado no redirecionamento 307 (GHSA-86qp-5c8j-p5mr, GHSA-jp82-jpqv-5vv3) ----

def _app_fila():
    app = FastAPI()
    rt = APIRouter(prefix="/fila")

    @rt.get("/")
    async def fila():
        return {"ok": True}

    app.include_router(rt)
    return app


def test_redirecionamento_307_com_host_valido_preserva_o_host():
    status, cab, _ = http(_app_fila(), "GET", "/fila", [("host", "api.exemplo")])
    assert status == 307
    assert cab["location"] == "http://api.exemplo/fila/"


@pytest.mark.parametrize("host", ["evil.example/../admin", "a@evil.example", "evil.example:abc", "evil.example x",
                                  "[::1", "evil.example?x=1", "evil.example#x"])
def test_redirecionamento_307_ignora_host_malformado(host):
    status, cab, _ = http(_app_fila(), "GET", "/fila", [("host", host)])
    assert status == 307
    destino = urlsplit(cab["location"])
    assert destino.netloc == f"{SERVIDOR[0]}:{SERVIDOR[1]}"
    assert destino.path == "/fila/"
    assert "evil" not in cab["location"]


# --- D7: Content-Type estrito, com a resposta 422 sanitizada (M-12) ------------------------

class Dados(BaseModel):
    senha: str


def _app_json():
    app = FastAPI()
    app.add_exception_handler(RequestValidationError, tratar_erro_validacao)

    @app.post("/json")
    async def recebe(d: Dados):
        return {"ok": True}

    return app


@pytest.mark.parametrize("ct", ["application/json", "application/json; charset=utf-8"])
def test_json_com_content_type_json_e_aceito(ct):
    status, _, _ = http(_app_json(), "POST", "/json", [("content-type", ct)], b'{"senha": "abc123"}')
    assert status == 200


@pytest.mark.parametrize("headers", [pytest.param([], id="sem-content-type"),
                                     pytest.param([("content-type", "text/plain")], id="text-plain")])
def test_json_sem_content_type_json_e_recusado_sem_ecoar_o_corpo(headers):
    segredo = "segredo-" + secrets.token_hex(8)
    corpo = json.dumps({"senha": segredo}).encode()
    status, _, texto = http(_app_json(), "POST", "/json", headers, corpo)
    assert status == 422
    assert segredo not in texto
    detalhe = json.loads(texto)["detail"]
    assert detalhe and all(set(e) == {"loc", "msg", "type"} for e in detalhe)


def test_strict_content_type_nao_foi_desabilitado_no_main():
    assert "strict_content_type" not in MAIN.read_text(encoding="utf-8")


# --- CORS com a configuração do app/main.py --------------------------------------------------

def _cors_do_main():
    arvore = ast.parse(MAIN.read_text(encoding="utf-8"))
    origens = None
    for no in ast.walk(arvore):
        if isinstance(no, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "origins" for t in no.targets):
            origens = ast.literal_eval(no.value)
    for no in ast.walk(arvore):
        if (isinstance(no, ast.Call) and getattr(no.func, "attr", None) == "add_middleware"
                and no.args and getattr(no.args[0], "id", None) == "CORSMiddleware"):
            kw = {}
            for k in no.keywords:
                kw[k.arg] = origens if (isinstance(k.value, ast.Name) and k.value.id == "origins") else ast.literal_eval(k.value)
            return kw
    raise AssertionError("CORSMiddleware não encontrado em app/main.py")


def _app_cors():
    app = FastAPI()
    app.add_middleware(CORSMiddleware, **_cors_do_main())

    @app.post("/x")
    async def x():
        return {"ok": True}

    return app


@pytest.mark.parametrize("origem", ["http://localhost:3000", "https://sistemagerenciamentofila.vercel.app",
                                    "https://outra-previa.vercel.app"])
def test_cors_preflight_de_origem_permitida(origem):
    status, cab, _ = http(_app_cors(), "OPTIONS", "/x", [("origin", origem), ("access-control-request-method", "POST"),
                                                         ("access-control-request-headers", "authorization,content-type")])
    assert status == 200
    assert cab["access-control-allow-origin"] == origem
    assert cab["access-control-allow-credentials"] == "true"


@pytest.mark.parametrize("origem", ["https://evil.example", "http://localhost:3001", "https://vercel.app.evil.example"])
def test_cors_preflight_de_origem_nao_permitida(origem):
    status, cab, _ = http(_app_cors(), "OPTIONS", "/x", [("origin", origem), ("access-control-request-method", "POST")])
    assert status == 400
    assert "access-control-allow-origin" not in cab


def test_cors_expoe_retry_after_em_requisicao_simples():
    _, cab, _ = http(_app_cors(), "POST", "/x", [("origin", "http://localhost:3000"), ("content-type", "application/json")],
                     b"{}")
    assert cab["access-control-allow-origin"] == "http://localhost:3000"
    assert "retry-after" in cab["access-control-expose-headers"].lower()


# --- lifespan ---------------------------------------------------------------------------------

def test_lifespan_executa_inicio_e_fim():
    eventos = []

    @asynccontextmanager
    async def lifespan(app):
        eventos.append("inicio")
        yield
        eventos.append("fim")

    app = FastAPI(lifespan=lifespan)
    entradas = iter([{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}])
    enviados = []

    async def receive():
        return next(entradas)

    async def send(m):
        enviados.append(m["type"])

    _executar(app({"type": "lifespan", "asgi": {"version": "3.0"}, "state": {}}, receive, send))
    assert eventos == ["inicio", "fim"]
    assert enviados == ["lifespan.startup.complete", "lifespan.shutdown.complete"]


def test_main_registra_lifespan_e_o_tratador_de_validacao():
    arvore = ast.parse(MAIN.read_text(encoding="utf-8"))
    chamadas = [n for n in ast.walk(arvore) if isinstance(n, ast.Call)]
    assert any(getattr(c.func, "id", None) == "FastAPI" and any(k.arg == "lifespan" for k in c.keywords) for c in chamadas)
    assert any(getattr(c.func, "attr", None) == "add_exception_handler"
               and [getattr(a, "id", None) for a in c.args] == ["RequestValidationError", "tratar_erro_validacao"]
               for c in chamadas)
    assert not any(getattr(c.func, "attr", None) == "on_event" for c in chamadas)


# --- WebSocket: aceite, fechamento 1008 com motivo e desconexão ------------------------------

def _ws(app, entradas):
    fila_entradas, enviados = iter(entradas), []

    async def receive():
        return next(fila_entradas)

    async def send(m):
        enviados.append(m)

    escopo = {"type": "websocket", "asgi": {"version": "3.0"}, "http_version": "1.1", "scheme": "ws", "path": "/ws",
              "raw_path": b"/ws", "query_string": b"", "root_path": "", "headers": [(b"host", b"api.exemplo")],
              "client": ("127.0.0.1", 1), "server": SERVIDOR, "subprotocols": []}
    _executar(app(escopo, receive, send))
    return enviados


def _app_ws(registro):
    app = FastAPI()

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        try:
            mensagem = await websocket.receive_text()
        except WebSocketDisconnect as exc:
            registro.append(("desconectado", exc.code))
            return
        registro.append(("recebido", mensagem))
        await websocket.close(code=1008, reason="Token nao fornecido")

    return app


def test_websocket_aceita_e_fecha_com_1008_e_motivo():
    registro = []
    enviados = _ws(_app_ws(registro), [{"type": "websocket.connect"},
                                       {"type": "websocket.receive", "text": '{"token": ""}'}])
    assert [m["type"] for m in enviados] == ["websocket.accept", "websocket.close"]
    assert enviados[1]["code"] == 1008
    assert enviados[1]["reason"] == "Token nao fornecido"
    assert registro == [("recebido", '{"token": ""}')]


def test_websocket_disconnect_e_entregue_ao_endpoint():
    registro = []
    _ws(_app_ws(registro), [{"type": "websocket.connect"}, {"type": "websocket.disconnect", "code": 1001}])
    assert registro == [("desconectado", 1001)]
