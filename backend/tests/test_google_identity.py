"""Google Identity (G-01 a G-10; decisões D-G1 a D-G4).

Somente dados sintéticos, coleções simuladas e verificadores locais: nenhuma rede, nenhum banco.
A verificação do token usa o google-auth real (``id_token.verify_oauth2_token``) com uma chave RSA
e um certificado gerados aqui e servidos por um transporte simulado: isso exercita o tratamento
de assinatura, audiência, emissor e validade pela biblioteca, mas NÃO comprova a validação
criptográfica contra os certificados reais do Google (validação futura, com autorização própria).
"""
import ast
import copy
import datetime
import json
import logging
import threading
import time
import types
from pathlib import Path

import pytest
from bson import ObjectId
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import HTTPException, Request
from google.auth import crypt
from google.auth import exceptions as gexc
from google.auth import jwt as gjwt
from pymongo.errors import DuplicateKeyError, ServerSelectionTimeoutError

from app.schemas.client_schema import ClientLogin, GoogleLoginRequest
from app.utils import login_google as lg
from app.utils import password_reset as pr
from scripts import indice_google_sub as idx  # noqa: E402  (não conecta na importação)

BACKEND = Path(__file__).resolve().parents[1]
ROTAS = BACKEND / "app" / "routes"
CLIENT_ID = "123456789-abcdef0123.apps.googleusercontent.com"
SUB = "109876543210987654321"
OUTRO_SUB = "100000000000000000001"
EMAIL = "pessoa.ficticia@exemplo.com"
PROIBIDOS_EM_LOG = (SUB, OUTRO_SUB, EMAIL, "exemplo.com", "mongodb://", "detalhe interno")


# --------------------------------------------------------------------------- coleção simulada
def _tipo(v):
    return {str: "string", bool: "bool", int: "int", float: "double"}.get(type(v), type(v).__name__)


def _casa_cond(doc, campo, cond):
    # Semântica do MongoDB para arrays: igualdade e $type também casam elementos do array.
    presente = campo in doc
    valor = doc.get(campo)
    elementos = valor if isinstance(valor, list) else []
    if not isinstance(cond, dict):
        return presente and (valor == cond or cond in elementos)
    for op, arg in cond.items():
        if op == "$exists" and presente != arg:
            return False
        if op == "$type" and not (presente and (_tipo(valor) == arg or (arg == "array" and isinstance(valor, list))
                                                or any(_tipo(x) == arg for x in elementos))):
            return False
        if op == "$not" and _casa_cond(doc, campo, arg):
            return False
    return True


class Clientes:
    """Coleção com índices únicos simulados: email (total) e google_sub (parcial, só strings)."""

    def __init__(self, unicos=True, atraso=0.0):
        self.docs = []
        self.escritas = []
        self.unicos = unicos
        self.atraso = atraso
        self.falha = None
        self.antes_insert = None
        self.depois_insert_some = False
        self.indices = {"_id_": {"v": 2, "key": [("_id", 1)]}}
        self.criados = []
        self.lock = threading.RLock()

    def _op(self):
        if self.atraso:
            time.sleep(self.atraso)
        if self.falha:
            raise self.falha

    def inserir(self, **doc):
        doc.setdefault("_id", ObjectId())
        self.docs.append(doc)
        return doc

    def _projetar(self, d, projecao):
        if not projecao:
            return copy.deepcopy(d)
        campos = [c for c, v in projecao.items() if v]
        saida = {c: copy.deepcopy(d[c]) for c in campos if c in d}
        if projecao.get("_id", 1):
            saida["_id"] = d["_id"]
        return saida

    def find(self, filtro, projecao=None):
        self._op()
        with self.lock:
            encontrados = [self._projetar(d, projecao) for d in self.docs
                           if all(_casa_cond(d, c, v) for c, v in filtro.items())]

        def gerar():
            yield from encontrados
        return gerar()

    def find_one(self, filtro, projecao=None):
        return next(iter(self.find(filtro, projecao)), None)

    def count_documents(self, filtro):
        return sum(1 for _ in self.find(filtro))

    def estimated_document_count(self):
        return len(self.docs)

    def insert_one(self, doc):
        self._op()
        if self.antes_insert:
            self.antes_insert(self)
        with self.lock:
            if self.unicos:
                for d in self.docs:
                    if d.get("email") == doc.get("email") or (
                            isinstance(doc.get("google_sub"), str) and d.get("google_sub") == doc["google_sub"]):
                        raise DuplicateKeyError("E11000 duplicate key " + str(doc.get("email")), 11000)
            novo = dict(copy.deepcopy(doc), _id=ObjectId())
            self.docs.append(novo)
            self.escritas.append("insert")
        if self.depois_insert_some:
            self.docs.remove(novo)
        return types.SimpleNamespace(inserted_id=novo["_id"])

    def update_one(self, filtro, atualizacao):
        self._op()
        with self.lock:
            for d in self.docs:
                if all(_casa_cond(d, c, v) for c, v in filtro.items()):
                    d.update(atualizacao.get("$set", {}))
                    self.escritas.append("update")
                    return

    def index_information(self):
        return copy.deepcopy(self.indices)

    def create_index(self, chaves, **opcoes):
        self.criados.append((chaves, opcoes))
        self.indices[opcoes["name"]] = {"v": 2, "key": list(chaves),
                                        **{k: v for k, v in opcoes.items() if k != "name"}}


def _idinfo(**kw):
    base = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": SUB, "email": EMAIL,
            "email_verified": True, "name": "Pessoa Ficticia"}
    base.update(kw)
    return base


def _sem(chave):
    return {k: v for k, v in _idinfo().items() if k != chave}


def _erro(chamada):
    with pytest.raises(lg.ErroLoginGoogle) as e:
        chamada()
    assert e.value.__cause__ is None
    return e.value


def _sem_dados(texto):
    for proibido in PROIBIDOS_EM_LOG:
        assert proibido not in texto


# --------------------------------------------------------------------------- resolução (sub)
def test_novo_usuario_google_criado_com_google_sub_e_perfil_cliente():
    users = Clientes()
    user = lg.resolver_usuario_google(_idinfo(role="admin", _id="forjado", email="Pessoa.Ficticia@Exemplo.com"), users)
    assert user["google_sub"] == SUB and user["email"] == EMAIL and user["role"] == "cliente"
    assert user["google_auth"] is True and "senha" not in user and user["_id"] != "forjado"
    assert len(users.docs) == 1 and users.escritas == ["insert"]


def test_identidade_vinculada_entra_sem_escrita():
    users = Clientes()
    conta = users.inserir(email=EMAIL, role="cliente", google_auth=True, google_sub=SUB)
    assert lg.resolver_usuario_google(_idinfo(), users)["_id"] == conta["_id"]
    assert users.escritas == []


def test_mesmo_sub_com_email_alterado_entra_na_conta_vinculada_sem_alterar_email():
    users = Clientes()
    conta = users.inserir(email="antigo@exemplo.com", role="cliente", google_auth=True, google_sub=SUB)
    outra = users.inserir(email=EMAIL, senha="hash", role="cliente")   # novo e-mail pertence a outra conta
    antes = copy.deepcopy(users.docs)
    user = lg.resolver_usuario_google(_idinfo(), users)
    assert user["_id"] == conta["_id"] and user["email"] == "antigo@exemplo.com" and user["_id"] != outra["_id"]
    assert users.docs == antes and users.escritas == []


@pytest.mark.parametrize("existente", [
    {"senha": "hash", "role": "cliente"},                                   # convencional (D-G1)
    {"google_auth": True, "role": "cliente"},                               # Google legada sem sub (D-G2)
    {"google_auth": True, "role": "cliente", "google_sub": OUTRO_SUB},      # mesmo e-mail, outro sub
    {"google_auth": True, "senha": "hash", "role": "cliente", lg.MARCA_MIGRACAO: True},
    {"senha": "hash", "role": "admin"},
    {"senha": "hash", "role": "barbeiro", "google_auth": True},
    {"senha": "hash", "role": " Admin ", "google_sub": OUTRO_SUB},
])
def test_mesmo_email_sem_identidade_vinculada_e_conflito_sem_alteracao(existente):
    users = Clientes()
    users.inserir(email=EMAIL, **existente)
    antes = copy.deepcopy(users.docs)
    erro = _erro(lambda: lg.resolver_usuario_google(_idinfo(), users))
    assert (erro.status_code, erro.detail) == (409, lg.MSG_CONFLITO)
    assert users.docs == antes and users.escritas == []


@pytest.mark.parametrize("role", ["admin", "barbeiro"])
def test_privilegiado_so_entra_com_sub_previamente_vinculado_e_nenhum_vinculo_e_criado(role):
    users = Clientes()
    conta = users.inserir(email=EMAIL, senha="hash", role=role, google_sub=SUB)
    user = lg.resolver_usuario_google(_idinfo(), users)
    assert user["_id"] == conta["_id"] and user["role"] == role and users.escritas == []
    sem_vinculo = Clientes()
    sem_vinculo.inserir(email=EMAIL, senha="hash", role=role)
    antes = copy.deepcopy(sem_vinculo.docs)
    assert _erro(lambda: lg.resolver_usuario_google(_idinfo(), sem_vinculo)).status_code == 409
    assert sem_vinculo.docs == antes and sem_vinculo.escritas == []


@pytest.mark.parametrize("idinfo", [
    _sem("sub"), _idinfo(sub=None), _idinfo(sub=""), _idinfo(sub=" "), _idinfo(sub=" " + SUB),
    _idinfo(sub=SUB + "\n"), _idinfo(sub="a b"), _idinfo(sub="ab\x00c"), _idinfo(sub="\x7f"),
    _idinfo(sub="sübject"), _idinfo(sub="x" * 256), _idinfo(sub=123), _idinfo(sub=True),
    _idinfo(sub=SUB.encode()), _idinfo(sub=[SUB]), _idinfo(sub={"$ne": None}),
])
def test_sub_ausente_ou_invalido_recusado_sem_acesso_ao_banco(idinfo):
    users = Clientes()
    users.falha = AssertionError("o banco não deveria ser consultado")
    erro = _erro(lambda: lg.resolver_usuario_google(idinfo, users))
    assert (erro.status_code, erro.detail) == (400, lg.MSG_FALHA_AUTENTICACAO)


@pytest.mark.parametrize("sub", ["x" * 255, "!", "~", "AbC-123_xyz"])
def test_sub_valido_nos_limites_e_preservado_sem_normalizacao(sub):
    users = Clientes()
    assert lg.resolver_usuario_google(_idinfo(sub=sub), users)["google_sub"] == sub


@pytest.mark.parametrize("valor", [None, False, "true", 1, "True", [True]])
def test_email_verified_diferente_de_true_recusado(valor):
    idinfo = _sem("email_verified") if valor is None else _idinfo(email_verified=valor)
    users = Clientes()
    users.falha = AssertionError("o banco não deveria ser consultado")
    assert _erro(lambda: lg.resolver_usuario_google(idinfo, users)).status_code == 400


def test_mongodb_indisponivel_503_generico_sem_dados(caplog):
    users = Clientes()
    users.falha = ServerSelectionTimeoutError("mongodb://usuario:senha@host detalhe interno")
    with caplog.at_level(logging.DEBUG):
        erro = _erro(lambda: lg.resolver_usuario_google(_idinfo(), users))
    assert (erro.status_code, erro.detail) == (503, lg.MSG_INDISPONIVEL)
    assert "ServerSelectionTimeoutError" in caplog.text
    _sem_dados(caplog.text + erro.detail)


def test_duplicidade_pela_mesma_identidade_recupera_a_conta_confirmada(caplog):
    users = Clientes()

    def concorrente(colecao):   # outra requisição do mesmo sub cria a conta antes desta inserção
        colecao.antes_insert = None
        colecao.inserir(email=EMAIL, role="cliente", google_auth=True, google_sub=SUB)
    users.antes_insert = concorrente
    with caplog.at_level(logging.DEBUG):
        user = lg.resolver_usuario_google(_idinfo(), users)
    assert user["google_sub"] == SUB and len(users.docs) == 1 and users.escritas == []
    _sem_dados(caplog.text)
    assert "E11000" not in caplog.text


@pytest.mark.parametrize("concorrente", [
    {"senha": "hash", "role": "cliente"},                                # cadastro convencional concorrente
    {"google_auth": True, "role": "cliente", "google_sub": OUTRO_SUB},   # outra identidade com o mesmo e-mail
])
def test_duplicidade_por_outra_conta_responde_409_sem_jwt(concorrente):
    users = Clientes()

    def corrida(colecao):
        colecao.antes_insert = None
        colecao.inserir(email=EMAIL, **concorrente)
    users.antes_insert = corrida
    erro = _erro(lambda: lg.resolver_usuario_google(_idinfo(), users))
    assert (erro.status_code, erro.detail) == (409, lg.MSG_CONFLITO)
    assert len(users.docs) == 1 and "google_sub" not in users.docs[0] or users.docs[0]["google_sub"] == OUTRO_SUB


def test_mesmo_sub_em_mais_de_uma_conta_e_ambiguo_409(caplog):
    users = Clientes(unicos=False)   # banco sem o índice de google_sub
    users.inserir(email="a@exemplo.com", role="cliente", google_sub=SUB)
    users.inserir(email="b@exemplo.com", role="admin", google_sub=SUB)
    with caplog.at_level(logging.DEBUG):
        erro = _erro(lambda: lg.resolver_usuario_google(_idinfo(), users))
    assert erro.status_code == 409 and users.escritas == []
    _sem_dados(caplog.text)


@pytest.mark.parametrize("outros", [
    [{"google_sub": [SUB]}],                                          # array que contém o sub
    [{"google_sub": [SUB, OUTRO_SUB], "role": "admin"}],
    [{"google_sub": [SUB]}, {"google_sub": SUB, "email": EMAIL}],     # array + conta legítima: ambíguo
])
def test_google_sub_em_array_nunca_autentica_e_responde_409(outros, caplog):
    users = Clientes(unicos=False)
    for i, extra in enumerate(outros):
        users.inserir(**{"email": f"outro{i}@exemplo.com", "role": "cliente", **extra})
    antes = copy.deepcopy(users.docs)
    with caplog.at_level(logging.DEBUG):
        erro = _erro(lambda: lg.resolver_usuario_google(_idinfo(), users))
    assert (erro.status_code, erro.detail) == (409, lg.MSG_CONFLITO)
    assert users.docs == antes and users.escritas == []
    _sem_dados(caplog.text)


@pytest.mark.parametrize("valor", [None, 123, {"sub": SUB}, True, [OUTRO_SUB], ""])
def test_google_sub_de_tipo_incorreto_em_outra_conta_nao_interfere(valor):
    users = Clientes(unicos=False)
    users.inserir(email="outro@exemplo.com", role="cliente", google_sub=valor)
    user = lg.resolver_usuario_google(_idinfo(), users)
    assert user["google_sub"] == SUB and user["email"] == EMAIL and len(users.docs) == 2


def test_releitura_apos_duplicidade_recusa_array_e_ambiguidade():
    for concorrentes in ([{"google_sub": [SUB]}], [{"google_sub": SUB}, {"google_sub": SUB, "role": "admin"}]):
        users = Clientes()

        def corrida(colecao, concorrentes=concorrentes):
            colecao.antes_insert = None
            for i, extra in enumerate(concorrentes):
                colecao.inserir(**{"email": EMAIL if i == 0 else f"x{i}@exemplo.com", "role": "cliente", **extra})
        users.antes_insert = corrida
        assert _erro(lambda: lg.resolver_usuario_google(_idinfo(), users)).status_code == 409


def test_privilegiado_vinculado_so_pelo_sub_exato_e_nunca_criado():
    for valor in ([SUB], SUB + " ", SUB.upper() + "X", OUTRO_SUB):
        users = Clientes(unicos=False)
        users.inserir(email=EMAIL, senha="hash", role="admin", google_sub=valor)
        antes = copy.deepcopy(users.docs)
        assert _erro(lambda: lg.resolver_usuario_google(_idinfo(), users)).status_code == 409
        assert users.docs == antes and users.escritas == []


def test_conta_criada_nao_relida_responde_409():
    users = Clientes()
    users.depois_insert_some = True
    assert _erro(lambda: lg.resolver_usuario_google(_idinfo(), users)).status_code == 409


def test_concorrencia_real_mesmo_sub_resulta_em_uma_unica_conta():
    users = Clientes(atraso=0.001)
    resultados, barreira = [], threading.Barrier(20)

    def tentar():
        barreira.wait()
        try:
            resultados.append(("ok", lg.resolver_usuario_google(_idinfo(), users)["_id"]))
        except lg.ErroLoginGoogle as erro:
            resultados.append(("erro", erro.status_code))
    threads = [threading.Thread(target=tentar) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(users.docs) == 1 and len(resultados) == 20
    assert {r[1] for r in resultados if r[0] == "ok"} == {users.docs[0]["_id"]}
    assert {r[1] for r in resultados if r[0] == "erro"} <= {409}


def test_concorrencia_real_cadastro_convencional_e_google_nunca_associa():
    users = Clientes(atraso=0.001)
    barreira, saida = threading.Barrier(2), {}

    def cadastro():
        barreira.wait()
        try:
            users.insert_one({"email": EMAIL, "senha": "hash", "role": "cliente"})
            saida["cadastro"] = "ok"
        except DuplicateKeyError:
            saida["cadastro"] = "duplicado"

    def google():
        barreira.wait()
        try:
            saida["google"] = lg.resolver_usuario_google(_idinfo(), users)
        except lg.ErroLoginGoogle as erro:
            saida["google"] = erro.status_code
    for _ in range(30):
        users.docs.clear()
        threads = [threading.Thread(target=cadastro), threading.Thread(target=google)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len(users.docs) == 1
        conta = users.docs[0]
        if saida["cadastro"] == "ok":
            assert saida["google"] == 409 and "google_sub" not in conta
        else:
            assert saida["google"]["_id"] == conta["_id"] and "senha" not in conta


# --------------------------------------------------------------------------- verificação do token
@pytest.fixture(scope="module")
def emissor():
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "emissor-simulado")])
    agora = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
            .serial_number(1).not_valid_before(agora - datetime.timedelta(days=1))
            .not_valid_after(agora + datetime.timedelta(days=1)).sign(chave, hashes.SHA256()))
    pem = chave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption())
    outra = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return {"pem": pem, "outra": outra, "certs": {"k1": cert.public_bytes(serialization.Encoding.PEM).decode()}}


def _token(emissor, chave="pem", kid="k1", **claims):
    agora = int(time.time())
    payload = dict(_idinfo(), iat=agora - 5, exp=agora + 600)
    payload.update(claims)
    return gjwt.encode(crypt.RSASigner.from_string(emissor[chave], key_id=kid), payload).decode()


class Transporte:
    def __init__(self, emissor, status=200, falha=None):
        self.emissor, self.status, self.falha, self.chamadas = emissor, status, falha, []

    def __call__(self, url, method="GET", body=None, headers=None, timeout=None, **kwargs):
        self.chamadas.append({"url": url, "timeout": timeout})
        if self.falha:
            raise self.falha
        return types.SimpleNamespace(status=self.status, data=json.dumps(self.emissor["certs"]).encode())


def test_token_valido_verificado_pelo_google_auth_com_prazo_de_rede(emissor):
    transporte = Transporte(emissor)
    idinfo = lg.verificar_token_google(_token(emissor), CLIENT_ID, transporte=transporte)
    assert idinfo["sub"] == SUB and idinfo["aud"] == CLIENT_ID
    assert [c["timeout"] for c in transporte.chamadas] == [lg.PRAZO_REDE_SEGUNDOS]


@pytest.mark.parametrize("caso", ["expirado", "audiencia", "emissor", "assinatura", "kid", "malformado", "futuro"])
def test_token_invalido_401_generico_sem_dados(emissor, caso, caplog):
    agora = int(time.time())
    tokens = {
        "expirado": lambda: _token(emissor, iat=agora - 7200, exp=agora - 3600),
        "audiencia": lambda: _token(emissor, aud="999-outro.apps.googleusercontent.com"),
        "emissor": lambda: _token(emissor, iss="https://emissor.invalido"),
        "assinatura": lambda: _token(emissor, chave="outra"),
        "kid": lambda: _token(emissor, kid="desconhecido"),
        "malformado": lambda: "nao.e.um-jwt",
        "futuro": lambda: _token(emissor, iat=agora + 3600, exp=agora + 7200),
    }
    token = tokens[caso]()
    with caplog.at_level(logging.DEBUG):
        erro = _erro(lambda: lg.verificar_token_google(token, CLIENT_ID, transporte=Transporte(emissor)))
    assert (erro.status_code, erro.detail) == (401, lg.MSG_FALHA_AUTENTICACAO)
    assert token not in caplog.text and "Token expired" not in caplog.text


@pytest.mark.parametrize("token", ["", None, 123, b"abc", "x" * (lg.TOKEN_TAMANHO_MAXIMO + 1)])
def test_token_vazio_tipo_errado_ou_grande_recusado_sem_rede(token):
    transporte = Transporte({"certs": {}})
    assert _erro(lambda: lg.verificar_token_google(token, CLIENT_ID, transporte=transporte)).status_code == 401
    assert transporte.chamadas == []


@pytest.mark.parametrize("transporte", [
    lambda e: Transporte(e, falha=gexc.TransportError("mongodb:// detalhe interno")),
    lambda e: Transporte(e, status=500),
])
def test_falha_de_rede_503_generico(emissor, transporte, caplog):
    with caplog.at_level(logging.DEBUG):
        erro = _erro(lambda: lg.verificar_token_google(_token(emissor), CLIENT_ID, transporte=transporte(emissor)))
    assert (erro.status_code, erro.detail) == (503, lg.MSG_INDISPONIVEL)
    assert "TransportError" in caplog.text
    _sem_dados(caplog.text)


def test_excecao_inesperada_do_verificador_nao_vira_credencial_invalida():
    def explodir(*a):
        raise RuntimeError("falha interna")
    with pytest.raises(RuntimeError):
        lg.verificar_token_google("t", CLIENT_ID, verificar=explodir, transporte=lambda *a, **k: None)


def test_transporte_proprio_tem_prazo_e_sessao_fechada(monkeypatch):
    estado = {}

    class Sessao:
        def close(self):
            estado["fechada"] = True

    class RequestFalso:
        def __init__(self):
            self.session = Sessao()

        def __call__(self, url, method="GET", body=None, headers=None, timeout=None, **kw):
            estado["timeout"] = timeout
            raise gexc.TransportError("x")
    monkeypatch.setattr(lg, "google_requests", types.SimpleNamespace(Request=RequestFalso))

    def verificar(token, request, audiencia):
        estado["audiencia"] = audiencia
        request("https://certs.invalid", method="GET")
    assert _erro(lambda: lg.verificar_token_google("t", CLIENT_ID, verificar=verificar)).status_code == 503
    assert estado == {"audiencia": CLIENT_ID, "timeout": lg.PRAZO_REDE_SEGUNDOS, "fechada": True}


# --------------------------------------------------------------------------- configuração (D-G4)
def test_client_id_ausente_desabilita_e_valido_e_usado_sem_alteracao():
    assert lg.carregar_client_id_google({}) is None
    assert lg.carregar_client_id_google({"GOOGLE_CLIENT_ID": CLIENT_ID}) == CLIENT_ID


@pytest.mark.parametrize("valor", [
    "", " ", CLIENT_ID + " ", " " + CLIENT_ID, CLIENT_ID + "\n", "abc-def.apps.googleusercontent.com",
    "123-ABC.apps.googleusercontent.com", "123-abc.apps.googleusercontent.com.evil.com",
    "123-abc.apps.googleusercontent.co", "123.apps.googleusercontent.com", "-abc.apps.googleusercontent.com",
    "123-abc.apps.googleusercontent.com,456-def.apps.googleusercontent.com",
])
def test_client_id_invalido_impede_inicializacao_sem_expor_valor(valor):
    with pytest.raises(lg.ConfiguracaoGoogleInvalida) as e:
        lg.carregar_client_id_google({"GOOGLE_CLIENT_ID": valor})
    assert (valor.strip() or "§") not in str(e.value)


def test_rotas_sem_client_id_fixo_e_configuracao_lida_na_importacao():
    texto = (ROTAS / "auth_routes.py").read_text(encoding="utf-8")
    assert "googleusercontent" not in texto and "1063455431163" not in texto
    arvore = ast.parse(texto)
    atrib = [ast.unparse(n) for n in arvore.body if isinstance(n, ast.Assign)
             and ast.unparse(n.targets[0]) == "GOOGLE_CLIENT_ID"]
    assert atrib == ["GOOGLE_CLIENT_ID = carregar_client_id_google(os.environ)"]
    assert "id_token" not in texto and "verify_oauth2_token" not in texto


# --------------------------------------------------------------------------- rotas
class Protecao:
    def __init__(self, bloquear=False):
        self.chamadas = []
        self.bloquear = bloquear

    async def google(self, request):
        self.chamadas.append("google")
        if self.bloquear:
            raise HTTPException(status_code=429, detail="limite")

    async def login(self, request, email):
        self.chamadas.append("login")


class Pwd:
    def __init__(self, falha=None):
        self.verificacoes = 0
        self.falha = falha

    def verify(self, senha, hash_):
        self.verificacoes += 1
        if self.falha:
            raise self.falha
        return hash_ == "HASH:" + senha


def _conduzir(coro):
    """Conduz a corrotina sem event loop (a trava do conftest bloqueia o socketpair do loop no Windows)."""
    try:
        coro.send(None)
    except StopIteration as fim:
        return fim.value
    coro.close()
    raise AssertionError("a rota não deveria suspender fora do executor")


async def em_thread(funcao, *args):
    """Executor de teste: roda a função numa thread real separada (como o threadpool do Starlette)."""
    saida = {}

    def alvo():
        try:
            saida["valor"] = funcao(*args)
        except BaseException as erro:  # noqa: BLE001 - repassada ao chamador
            saida["erro"] = erro
    t = threading.Thread(target=alvo)
    t.start()
    t.join()
    if "erro" in saida:
        raise saida["erro"]
    return saida["valor"]


def _rotas(users, verificar=None, client_id=CLIENT_ID, prot=None, pwd=None, resolver=None):
    registro = {"tokens": [], "threads": {}}

    def verificar_padrao(token, cid):
        registro["tokens"].append((token, cid))
        registro["threads"]["verificar"] = threading.get_ident()
        return _idinfo()

    def resolver_padrao(idinfo, colecao):
        registro["threads"]["resolver"] = threading.get_ident()
        return lg.resolver_usuario_google(idinfo, colecao)
    g = {
        "HTTPException": HTTPException, "Request": Request, "GoogleLoginRequest": GoogleLoginRequest,
        "ClientLogin": ClientLogin, "protecao": prot or Protecao(), "users_collection": users,
        "pwd_context": pwd or Pwd(), "create_access_token": lambda data: "jwt:" + json.dumps(data, sort_keys=True),
        "verificar_token_google": verificar or verificar_padrao, "run_in_threadpool": em_thread,
        "resolver_usuario_google": resolver or resolver_padrao, "ErroLoginGoogle": lg.ErroLoginGoogle,
        "GOOGLE_CLIENT_ID": client_id, "MSG_GOOGLE_INDISPONIVEL": lg.MSG_INDISPONIVEL,
        "MSG_FALHA_INTERNA": "Não foi possível concluir o login. Tente novamente mais tarde.",
        "logger": logging.getLogger("teste.google_identity"),
    }
    arvore = ast.parse((ROTAS / "auth_routes.py").read_text(encoding="utf-8"))
    corpo = [n for n in arvore.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
             and n.name in ("google_login", "login")]
    for n in corpo:
        n.decorator_list = []
    exec(compile(ast.Module(body=corpo, type_ignores=[]), "auth_routes.py", "exec"), g)
    return g, registro


def _req():
    return Request({"type": "http", "method": "POST", "path": "/auth/google", "headers": [],
                    "client": ("192.0.2.10", 1234)})


def _google(g, token="tok.sintetico"):
    try:
        return threading.get_ident(), _conduzir(g["google_login"](GoogleLoginRequest(token=token), _req()))
    except HTTPException as erro:
        return None, erro


def test_rota_executa_verificacao_e_resolucao_fora_do_event_loop_e_preserva_resposta():
    users = Clientes()
    g, reg = _rotas(users)
    loop_thread, resposta = _google(g)
    assert reg["threads"]["verificar"] != loop_thread and reg["threads"]["resolver"] != loop_thread
    assert reg["tokens"] == [("tok.sintetico", CLIENT_ID)]
    conta = users.docs[0]
    assert set(resposta) == {"access_token", "token_type", "user"} and resposta["token_type"] == "bearer"
    assert resposta["user"] == {"id": str(conta["_id"]), "email": EMAIL, "role": "cliente", "usuario": conta["usuario"]}
    assert json.loads(resposta["access_token"][4:]) == {"id": str(conta["_id"]), "email": EMAIL, "role": "cliente"}


def test_rota_ignora_role_e_identificador_enviados_pelo_cliente():
    dados = GoogleLoginRequest(**{"token": "t", "role": "admin", "id": "x", "google_sub": OUTRO_SUB})
    assert dados.model_dump() == {"token": "t"}


def test_rota_limite_de_taxa_antes_de_tudo_e_sem_client_id_503():
    users = Clientes()
    prot = Protecao(bloquear=True)
    g, reg = _rotas(users, prot=prot)
    _, erro = _google(g)
    assert erro.status_code == 429 and reg["tokens"] == [] and users.docs == []
    g, reg = _rotas(users, client_id=None)
    _, erro = _google(g)
    assert (erro.status_code, erro.detail) == (503, lg.MSG_INDISPONIVEL) and reg["tokens"] == []


@pytest.mark.parametrize("status,detalhe", [(401, lg.MSG_FALHA_AUTENTICACAO), (409, lg.MSG_CONFLITO),
                                            (503, lg.MSG_INDISPONIVEL), (400, lg.MSG_EMAIL_NAO_VERIFICADO)])
def test_rota_repassa_erros_genericos(status, detalhe):
    def verificar(token, cid):
        raise lg.ErroLoginGoogle(status, detalhe)
    g, _ = _rotas(Clientes(), verificar=verificar)
    _, erro = _google(g)
    assert (erro.status_code, erro.detail) == (status, detalhe)


def test_rota_falha_inesperada_500_generico_sem_texto_e_httpexception_preservada(caplog):
    def explodir(idinfo, users):
        raise RuntimeError("detalhe interno mongodb:// " + EMAIL)
    g, _ = _rotas(Clientes(), resolver=explodir)
    with caplog.at_level(logging.DEBUG):
        _, erro = _google(g)
    assert erro.status_code == 500 and erro.detail == g["MSG_FALHA_INTERNA"]
    assert "RuntimeError" in caplog.text
    _sem_dados(caplog.text + erro.detail)

    def http(idinfo, users):
        raise HTTPException(status_code=418, detail="intencional")
    g, _ = _rotas(Clientes(), resolver=http)
    assert _google(g)[1].status_code == 418


def test_rota_fonte_sem_str_da_excecao_e_com_ordem_segura():
    arvore = ast.parse((ROTAS / "auth_routes.py").read_text(encoding="utf-8"))
    (no,) = [n for n in arvore.body if getattr(n, "name", "") == "google_login"]
    fonte = ast.unparse(no)
    assert "str(e" not in fonte and "str(erro)" not in fonte
    assert ast.unparse(no.body[0]) == "await protecao.google(request)"
    assert fonte.index("protecao.google") < fonte.index("GOOGLE_CLIENT_ID is None") < fonte.index("run_in_threadpool")
    assert "run_in_threadpool(verificar_token_google, dados.token, GOOGLE_CLIENT_ID)" in fonte
    importacoes = [ast.unparse(n) for n in arvore.body if isinstance(n, ast.ImportFrom)]
    assert "from starlette.concurrency import run_in_threadpool" in importacoes
    assert "run_in_threadpool(lambda: resolver_usuario_google(idinfo, users_collection))" in fonte


# --------------------------------------------------------------------------- login convencional (G-05)
def _login(g, email=EMAIL, senha="segredo"):
    try:
        return _conduzir(g["login"](ClientLogin(email=email, senha=senha), _req()))
    except HTTPException as erro:
        return erro


@pytest.mark.parametrize("extra", [{}, {"senha": None}, {"senha": ""}, {"senha": 123}])
def test_login_convencional_em_conta_sem_senha_resposta_generica(extra):
    users = Clientes()
    users.inserir(email=EMAIL, role="cliente", google_auth=True, google_sub=SUB, **extra)
    pwd = Pwd()
    g, _ = _rotas(users, pwd=pwd)
    erro = _login(g)
    assert (erro.status_code, erro.detail) == (400, "Email ou senha inválidos") and pwd.verificacoes == 0


def test_login_convencional_hash_irreconhecivel_generico_e_demais_falhas_preservadas(caplog):
    users = Clientes()
    users.inserir(email=EMAIL, role="cliente", senha="formato-desconhecido")
    g, _ = _rotas(users, pwd=Pwd(falha=ValueError("hash could not be identified")))
    with caplog.at_level(logging.DEBUG):
        erro = _login(g)
    assert (erro.status_code, erro.detail) == (400, "Email ou senha inválidos")
    assert "formato-desconhecido" not in caplog.text
    g, _ = _rotas(users, pwd=Pwd(falha=RuntimeError("backend bcrypt ausente")))
    with pytest.raises(RuntimeError):
        _login(g)


def test_login_convencional_valido_preservado():
    users = Clientes()
    users.inserir(email=EMAIL, role="cliente", senha="HASH:segredo", google_sub=SUB)
    g, _ = _rotas(users)
    assert _login(g)["user"]["email"] == EMAIL
    assert _login(g, senha="errada").status_code == 400


# --------------------------------------------------------------------------- recuperação (D-G3)
@pytest.mark.parametrize("conta,envia", [
    ({"google_auth": True}, False),
    ({"google_sub": SUB}, False),
    ({"google_auth": True, "google_sub": SUB, "senha": ""}, False),
    ({"google_auth": True, "senha": None}, False),
    ({"google_auth": True, "senha": "$2b$12$" + "a" * 21 + "." + "b" * 30 + "."}, True),   # hash reconhecido (R09)
    ({"google_auth": True, "senha": "hash-valido"}, False),    # texto não bcrypt não é credencial (R09)
    ({"senha": "hash-valido"}, True),                          # convencional
    ({}, True),                                                # legado sem marca Google (comportamento A-01/A-02)
])
def test_recuperacao_nao_cria_senha_em_conta_somente_google(monkeypatch, conta, envia):
    monkeypatch.setattr(pr, "create_reset_token", lambda uid, jti: "token-sintetico")
    users = Clientes()
    users.inserir(email=EMAIL, role="cliente", **conta)
    antes = copy.deepcopy(users.docs)
    enviados = []
    resposta = pr.solicitar_redefinicao(EMAIL, users, lambda dest, link: enviados.append(dest),
                                        environ={"FRONTEND_URL": "https://exemplo.invalid"})
    assert resposta == {"msg": pr.MENSAGEM_GENERICA}
    assert (enviados == [EMAIL]) is envia
    if not envia:
        assert users.docs == antes


def test_rota_de_recuperacao_inalterada_com_limite_e_resposta_generica():
    fonte = ast.unparse([n for n in ast.parse((ROTAS / "auth_routes.py").read_text(encoding="utf-8")).body
                         if getattr(n, "name", "") == "forgot_password"][0])
    assert "await protecao.recuperacao(request, dados.email)" in fonte
    assert "solicitar_redefinicao(dados.email, users_collection, send_reset_email)" in fonte


# --------------------------------------------------------------------------- logs
def test_logs_do_modulo_registram_apenas_textos_fixos_ou_tipos():
    arvore = ast.parse((BACKEND / "app" / "utils" / "login_google.py").read_text(encoding="utf-8"))
    for no in ast.walk(arvore):
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and ast.unparse(no.func.value) == "logger":
            assert isinstance(no.args[0], ast.Constant)
            for arg in no.args[1:]:
                assert ast.unparse(arg).startswith("type(") and ast.unparse(arg).endswith(").__name__")


# --------------------------------------------------------------------------- índice de google_sub
def _db(colecao=None):
    return {"clientes": colecao or Clientes()}


def _rodar(argv, db, capsys, env=None):
    class Cliente:
        def __getitem__(self, nome):
            return db

        def close(self):
            pass
    codigo = idx.main(argv, env if env is not None else {"MONGO_URL": "mongodb://u:p@host/x"}, lambda url: Cliente())
    return codigo, capsys.readouterr().out


def test_indice_inspecao_padrao_nao_cria_e_aplicacao_confirmada_cria_espec_exata(capsys):
    db = _db()
    codigo, saida = _rodar(["--banco", "t"], db, capsys)
    assert codigo == 1 and json.loads(saida)["estado"] == "ausente" and db["clientes"].criados == []
    codigo, saida = _rodar(["--banco", "t", "--aplicar", "--confirmar-indice", idx.INDICE], db, capsys)
    assert codigo == 0 and json.loads(saida)["resultado"] == "sucesso"
    assert db["clientes"].criados == [([("google_sub", 1)], {"name": "uniq_clientes_google_sub", "unique": True,
                                       "partialFilterExpression": {"google_sub": {"$type": "string"}}})]
    codigo, _ = _rodar(["--banco", "t", "--aplicar", "--confirmar-indice", idx.INDICE], db, capsys)
    assert codigo == 0 and len(db["clientes"].criados) == 1           # idempotente
    assert _rodar(["--banco", "t"], db, capsys)[0] == 0


@pytest.mark.parametrize("argv,env", [
    (["--banco", "t", "--aplicar"], None),
    (["--banco", "t", "--aplicar", "--confirmar-indice", "outro"], None),
    (["--banco", "t"], {}),
])
def test_indice_exige_confirmacao_e_url(argv, env, capsys):
    db = _db()
    assert _rodar(argv, db, capsys, env)[0] == 3 and db["clientes"].criados == []


@pytest.mark.parametrize("existente", [
    {"uniq_clientes_google_sub": {"key": [("google_sub", 1)], "unique": False,
                                  "partialFilterExpression": {"google_sub": {"$type": "string"}}}},
    {"uniq_clientes_google_sub": {"key": [("google_sub", 1)], "unique": True}},
    {"outro_nome": {"key": [("google_sub", 1)], "unique": True,
                    "partialFilterExpression": {"google_sub": {"$type": "string"}}}},
    {"uniq_clientes_google_sub": {"key": [("google_sub", 1)], "unique": True, "collation": {"locale": "en"},
                                  "partialFilterExpression": {"google_sub": {"$type": "string"}}}},
    {"uniq_clientes_google_sub": {"key": [("email", 1)], "unique": True}},
])
def test_indice_divergente_aborta_sem_criar_nem_remover(existente, capsys):
    col = Clientes()
    col.indices.update(existente)
    antes = copy.deepcopy(col.indices)
    codigo, saida = _rodar(["--banco", "t", "--aplicar", "--confirmar-indice", idx.INDICE], _db(col), capsys)
    assert codigo == 1 and json.loads(saida)["motivo"] == "indice_divergente"
    assert col.criados == [] and col.indices == antes


@pytest.mark.parametrize("docs,campo", [
    ([{"google_sub": 123}], "nao_textuais"),
    ([{"google_sub": [SUB]}], "nao_textuais"),                 # array de strings: $type "string" o alcançaria
    ([{"google_sub": [SUB]}, {"google_sub": SUB}], "nao_textuais"),
    ([{"google_sub": None}], "nao_textuais"),
    ([{"google_sub": {"v": SUB}}], "nao_textuais"),
    ([{"google_sub": ""}], "fora_do_formato"),
    ([{"google_sub": "com espaco"}], "fora_do_formato"),
    ([{"google_sub": SUB}, {"google_sub": SUB}], "grupos_repetidos"),
])
def test_indice_anomalias_contadas_sem_valores_e_aplicacao_abortada(docs, campo, capsys):
    col = Clientes()
    for d in docs:
        col.inserir(email=f"{ObjectId()}@exemplo.com", **d)
    antes = copy.deepcopy(col.docs)
    codigo, saida = _rodar(["--banco", "t", "--aplicar", "--confirmar-indice", idx.INDICE], _db(col), capsys)
    relatorio = json.loads(saida)
    assert codigo == 1 and relatorio["motivo"] == "anomalias" and relatorio["anomalias"][campo] >= 1
    assert col.criados == [] and col.docs == antes
    assert SUB not in saida and "com espaco" not in saida and "exemplo.com" not in saida and "u:p@" not in saida


def test_indice_conforme_com_type_numerico_e_falhas_sem_mensagem(capsys):
    col = Clientes()
    col.indices[idx.INDICE] = {"v": 2, "key": [("google_sub", 1)], "unique": True,
                               "partialFilterExpression": {"google_sub": {"$type": 2}}}
    assert _rodar(["--banco", "t"], _db(col), capsys)[0] == 0
    falha = Clientes()

    def criar(*a, **k):
        raise RuntimeError("E11000 dup key " + SUB)
    falha.create_index = criar
    codigo, saida = _rodar(["--banco", "t", "--aplicar", "--confirmar-indice", idx.INDICE], _db(falha), capsys)
    assert codigo == 2 and SUB not in saida and "RuntimeError" in saida
    conexao = Clientes()
    conexao.falha = ServerSelectionTimeoutError("mongodb://u:p@host")
    codigo, saida = _rodar(["--banco", "t"], _db(conexao), capsys)
    assert codigo == 3 and "u:p@" not in saida


def test_indice_script_independente_e_sem_operacoes_de_escrita_em_documentos():
    arvore = ast.parse((BACKEND / "scripts" / "indice_google_sub.py").read_text(encoding="utf-8"))
    importados = {n.module for n in ast.walk(arvore) if isinstance(n, ast.ImportFrom)}
    importados |= {a.name for n in ast.walk(arvore) if isinstance(n, ast.Import) for a in n.names}
    assert not any("indices_integridade" in (m or "") for m in importados)
    metodos = {n.func.attr for n in ast.walk(arvore) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not {m for m in metodos if m.startswith(("drop", "delete", "update", "insert", "replace", "remove", "rename"))}
    assert {"create_index", "index_information", "find"} <= metodos
