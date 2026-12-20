"""INF-16 (D1): compatibilidade e rejeições após a migração python-jose -> PyJWT.

Cobre só as lacunas da suíte existente: vetores emitidos pelo python-jose 3.3.0,
algoritmos não autorizados, confusão de algoritmo, cabeçalho ``crit``, claims
malformadas, ``jti`` não textual e o uso da mesma verificação pelo WebSocket.
Os tokens negativos são montados com ``hmac`` (sem biblioteca JWT), de modo que os
mesmos casos também podem ser executados contra o código anterior à migração.
Chave e tokens são sintéticos; nenhum segredo real é usado.
"""

import ast
import base64
import hashlib
import hmac
import importlib
import json
import re
import sys
from pathlib import Path

import pytest

MODULES = ("app.utils.jwt_config", "app.utils.jwt_handler", "app.dependencies.auth")
_AUSENTE = object()
BACKEND = Path(__file__).resolve().parents[1]

CHAVE = "inf16-chave-sintetica-de-teste-0123456789-abcdefghij"
UID = "64b7f0c2a1b2c3d4e5f60718"
JTI = "jti-sintetico-0123456789abcdefghij"
EXP = 4102444800  # 2100-01-01T00:00:00Z

# Emitidos pelo python-jose 3.3.0 (jwt.encode, HS256) com CHAVE; registro em
# C:\BarberFlow-Validacao\inf16\resultados\jwt\vetores-jose-3.3.0.txt.
VETOR_ACESSO = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJpZCI6IjY0YjdmMGMyYTFiMmMzZDRlNWY2MDcxOCIsImVtYWlsIjoiYUBleGVtcGxvLmludmFsaWQiLCJyb2xlIjoiY2xpZW50ZSIsImV4cCI6NDEwMjQ0NDgwMH0."
    "7Ka341Skd6gJUUZorfC26btYHyynCFVH5kHonbzZeyg"
)
CLAIMS_ACESSO = {"id": UID, "email": "a@exemplo.invalid", "role": "cliente", "exp": EXP}
VETOR_REDEFINICAO = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJ1c2VyX2lkIjoiNjRiN2YwYzJhMWIyYzNkNGU1ZjYwNzE4IiwidHlwZSI6InBhc3N3b3JkX3Jlc2VydCIsImV4cCI6NDEwMjQ0NDgwMCwianRpIjoianRpLXNpbnRldGljby0wMTIzNDU2Nzg5YWJjZGVmZ2hpaiJ9."
    "rdDZBEeCtk8ixmFXxXnNchMFNXWalyGQXCbBZYhHjDM"
)
CLAIMS_REDEFINICAO = {"user_id": UID, "type": "password_resert", "exp": EXP, "jti": JTI}


def _b64(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode()


def _json(obj) -> bytes:
    return json.dumps(obj, separators=(",", ":")).encode()


def _assinar(cabecalho: dict, corpo, chave: str = CHAVE, digest=hashlib.sha256) -> str:
    entrada = _b64(_json(cabecalho)) + "." + (_b64(_json(corpo)) if not isinstance(corpo, bytes) else _b64(corpo))
    assinatura = hmac.new(chave.encode(), entrada.encode(), digest).digest()
    return entrada + "." + _b64(assinatura)


@pytest.fixture
def carregar(monkeypatch):
    """Recarrega os módulos JWT com CHAVE e restaura sys.modules e os atributos dos pacotes-pai."""
    salvos = {n: sys.modules.get(n, _AUSENTE) for n in MODULES}
    pais = {}
    for n in MODULES:
        pai, _, attr = n.rpartition(".")
        if pai in sys.modules:
            pais[(pai, attr)] = getattr(sys.modules[pai], attr, _AUSENTE)

    def _load():
        monkeypatch.setenv("SECRET_KEY", CHAVE)
        monkeypatch.delenv("ACCESS_TOKEN_EXPIRE_MINUTES", raising=False)
        for n in MODULES:
            sys.modules.pop(n, None)
        return importlib.import_module("app.utils.jwt_handler"), importlib.import_module("app.dependencies.auth")

    yield _load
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


def _recusado(handler, auth, token):
    return auth.verify_token(token) is None and handler.verify_token(token) is None


# --- compatibilidade com tokens emitidos pelo python-jose -------------------------------

def test_token_de_acesso_emitido_pelo_python_jose_continua_valido(carregar):
    handler, auth = carregar()
    assert auth.verify_token(VETOR_ACESSO) == CLAIMS_ACESSO
    assert handler.verify_token(VETOR_ACESSO) == CLAIMS_ACESSO
    assert handler.verify_reset_claims(VETOR_ACESSO) is None


def test_token_de_redefinicao_emitido_pelo_python_jose_continua_valido(carregar):
    handler, auth = carregar()
    assert handler.verify_reset_claims(VETOR_REDEFINICAO) == (UID, JTI)
    assert handler.verify_reset_token(VETOR_REDEFINICAO) == UID
    assert auth.verify_token(VETOR_REDEFINICAO) is None


def test_pyjwt_reproduz_byte_a_byte_os_tokens_do_python_jose():
    jwt = pytest.importorskip("jwt")
    if not hasattr(jwt, "PyJWTError"):
        pytest.skip("biblioteca jwt instalada não é o PyJWT")
    assert jwt.encode(dict(CLAIMS_ACESSO), CHAVE, algorithm="HS256") == VETOR_ACESSO
    assert jwt.encode(dict(CLAIMS_REDEFINICAO), CHAVE, algorithm="HS256") == VETOR_REDEFINICAO


# --- algoritmos -------------------------------------------------------------------------

@pytest.mark.parametrize("alg,digest", [("HS384", hashlib.sha384), ("HS512", hashlib.sha512)])
def test_hmac_com_algoritmo_nao_autorizado_e_recusado(carregar, alg, digest):
    handler, auth = carregar()
    token = _assinar({"alg": alg, "typ": "JWT"}, {**CLAIMS_ACESSO}, digest=digest)
    assert _recusado(handler, auth, token)


@pytest.mark.parametrize("alg", ["RS256", "ES256", "PS256", "EdDSA", "NONE", "hs256"])
def test_cabecalho_com_algoritmo_nao_autorizado_e_assinatura_hmac_e_recusado(carregar, alg):
    handler, auth = carregar()
    token = _assinar({"alg": alg, "typ": "JWT"}, {**CLAIMS_ACESSO})
    assert _recusado(handler, auth, token)


def test_cabecalho_sem_alg_e_recusado(carregar):
    handler, auth = carregar()
    assert _recusado(handler, auth, _assinar({"typ": "JWT"}, {**CLAIMS_ACESSO}))


def test_cabecalho_crit_desconhecido_e_recusado(carregar):
    handler, auth = carregar()
    token = _assinar({"alg": "HS256", "typ": "JWT", "crit": ["x-inf16"], "x-inf16": 1}, {**CLAIMS_ACESSO})
    assert _recusado(handler, auth, token)


# --- claims malformadas -----------------------------------------------------------------

@pytest.mark.parametrize("corpo", [
    pytest.param({**CLAIMS_ACESSO, "exp": "amanha"}, id="exp-texto"),
    pytest.param({**CLAIMS_ACESSO, "nbf": EXP}, id="nbf-no-futuro"),
    pytest.param({**CLAIMS_ACESSO, "iat": "ontem"}, id="iat-texto"),
    pytest.param({**CLAIMS_ACESSO, "aud": "outro-servico"}, id="aud-inesperado"),
    pytest.param({**CLAIMS_ACESSO, "sub": 123}, id="sub-nao-textual"),
    pytest.param({**CLAIMS_ACESSO, "jti": 123}, id="jti-nao-textual"),
    pytest.param(b"[1,2,3]", id="corpo-lista"),
    pytest.param(b"nao-json", id="corpo-nao-json"),
])
def test_claims_malformadas_sao_recusadas(carregar, corpo):
    handler, auth = carregar()
    assert _recusado(handler, auth, _assinar({"alg": "HS256", "typ": "JWT"}, corpo))


@pytest.mark.parametrize("jti", [123, "", None])
def test_redefinicao_com_jti_invalido_e_recusada(carregar, jti):
    handler, _ = carregar()
    claims = {**CLAIMS_REDEFINICAO}
    if jti is None:
        claims.pop("jti")
    else:
        claims["jti"] = jti
    assert handler.verify_reset_claims(_assinar({"alg": "HS256", "typ": "JWT"}, claims)) is None


def test_redefinicao_com_type_diferente_e_recusada(carregar):
    handler, _ = carregar()
    token = _assinar({"alg": "HS256", "typ": "JWT"}, {**CLAIMS_REDEFINICAO, "type": "acesso"})
    assert handler.verify_reset_claims(token) is None
    assert handler.verify_reset_token(token) is None


def test_token_expirado_e_sinalizado_como_expirado(carregar):
    handler, auth = carregar()
    token = _assinar({"alg": "HS256", "typ": "JWT"}, {**CLAIMS_ACESSO, "exp": 1})
    assert auth.verify_token(token) == "expired"
    assert handler.verify_token(token) is None


# --- verificação estática ---------------------------------------------------------------

def _imports(caminho: Path):
    arvore = ast.parse(caminho.read_text(encoding="utf-8"))
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            for a in no.names:
                yield a.name, None
        elif isinstance(no, ast.ImportFrom):
            yield no.module or "", [a.name for a in no.names]


def test_websocket_usa_a_mesma_verificacao_de_token_da_api():
    imps = list(_imports(BACKEND / "app" / "routes" / "websocket.py"))
    assert ("app.dependencies.auth", ["verify_token"]) in imps
    assert not any(m.split(".")[0] in ("jwt", "jose") for m, _ in imps)


def test_aplicacao_nao_importa_python_jose():
    # Varredura textual (não AST): app/routes/estudo.py não compila (exceção G4 preexistente).
    padrao = re.compile(r"^\s*(from|import)\s+jose\b", re.M)
    arquivos = [*(BACKEND / "app").rglob("*.py"), *(BACKEND / "scripts").rglob("*.py"), BACKEND / "create_admin.py"]
    assert len(arquivos) > 10
    usos = [str(p) for p in arquivos if padrao.search(p.read_text(encoding="utf-8", errors="replace"))]
    assert usos == []
