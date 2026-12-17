"""A-02 — normalização de e-mail (RN-AUT-02, RN-AUT-03).

Testes unitários e estáticos, sem banco: coleções simuladas em memória.
"""
import ast
import contextlib
import copy
import importlib
import json
import logging
import secrets
import sys
from pathlib import Path

import pytest
from bson import ObjectId
from pydantic import ValidationError
from pymongo.errors import DuplicateKeyError

from app.schemas.barbeiro_schema import BarbeiroCreate
from app.schemas.client_schema import ClientCreate, ClientLogin, ForgotPasswordRequest
from app.utils import email_normalizacao as en
from app.utils import login_google as lg

mig = importlib.import_module("scripts.normalizar_emails")
idx = importlib.import_module("scripts.indices_integridade")

APP = Path(__file__).resolve().parents[1] / "app"
EMAIL = "Fulano.Silva+barba@Exemplo.COM"
NORM = "fulano.silva+barba@exemplo.com"


# --------------------------------------------------------------- coleção simulada
def _tipo(v):
    if v is None:
        return "null"
    if isinstance(v, str):
        return "string"
    if isinstance(v, ObjectId):
        return "objectId"
    return "outro"


def _casa_cond(doc, campo, cond):
    presente = campo in doc
    valor = doc.get(campo)
    if not isinstance(cond, dict):
        return presente and valor == cond
    for op, arg in cond.items():
        if op == "$exists":
            if presente != arg:
                return False
        elif op == "$type":
            tipos = arg if isinstance(arg, list) else [arg]
            if not presente or _tipo(valor) not in tipos:
                return False
        elif op == "$not":
            if _casa_cond(doc, campo, arg):
                return False
        else:
            raise AssertionError(op)
    return True


def _casa(doc, filtro):
    return all(_casa_cond(doc, c, v) for c, v in filtro.items())


class Resultado:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class Colecao:
    def __init__(self, unico_email=False):
        self.docs = []
        self.escritas = []
        self.unico_email = unico_email
        self.antes_update = None
        self.falhar_update = None

    def inserir(self, **doc):
        doc.setdefault("_id", ObjectId())
        self.docs.append(doc)
        return doc

    def find_one(self, filtro, projecao=None):
        for d in self.docs:
            if _casa(d, filtro):
                return copy.deepcopy(d)
        return None

    def find(self, filtro, projecao=None):
        campos = [c for c, v in (projecao or {}).items() if v]
        for d in [x for x in self.docs if _casa(x, filtro)]:
            yield {c: d[c] for c in ["_id", *campos] if c in d}

    def count_documents(self, filtro):
        return sum(1 for d in self.docs if _casa(d, filtro))

    def insert_one(self, doc):
        if self.unico_email and any(d.get("email") == doc.get("email") for d in self.docs):
            raise DuplicateKeyError("E11000 duplicate key", 11000,
                                    {"keyPattern": {"email": 1}, "keyValue": {"email": doc["email"]}})
        self.escritas.append(("insert", doc.get("email")))
        doc = dict(doc, _id=ObjectId())
        self.docs.append(doc)
        return Resultado(inserted_id=doc["_id"])

    def update_one(self, filtro, atualizacao):
        if self.antes_update:
            self.antes_update(self, filtro)
        if self.falhar_update:
            raise self.falhar_update
        for d in self.docs:
            if _casa(d, filtro):
                novo = atualizacao["$set"]
                alterou = any(d.get(k) != v for k, v in novo.items())
                d.update(novo)
                self.escritas.append(("update", d["_id"]))
                return Resultado(matched_count=1, modified_count=int(alterou))
        return Resultado(matched_count=0, modified_count=0)


class Banco(dict):
    def __missing__(self, nome):
        self[nome] = Colecao()
        return self[nome]


# --------------------------------------------------------------- normalização
@pytest.mark.parametrize("entrada,esperado", [
    ("  Fulano@Exemplo.com  ", "fulano@exemplo.com"),
    (EMAIL, NORM),
    ("a.b.c+x+y@sub.Dominio.com.BR", "a.b.c+x+y@sub.dominio.com.br"),
    ("\tJOAO@EX.COM\n", "joao@ex.com"),
])
def test_normalizar_strip_lower_preserva_pontos_e_mais(entrada, esperado):
    assert en.normalizar_email(entrada) == esperado
    assert en.normalizar_email(esperado) == esperado            # idempotente
    assert en.validar_e_normalizar(entrada) == esperado


def test_lower_e_nao_casefold():
    assert en.normalizar_email("STRASSEß@ex.com") == "strasseß@ex.com"


@pytest.mark.parametrize("valor", [None, 123, b"a@b.com", ["a@b.com"]])
def test_tipo_invalido(valor):
    with pytest.raises(en.EmailInvalido):
        en.normalizar_email(valor)


@pytest.mark.parametrize("valor", ["", "   ", "sem-arroba", "a@", "@b.com", "a b@c.com", "x@ex.com."])
def test_formato_invalido(valor):
    assert not en.email_valido(en.normalizar_email(valor))
    with pytest.raises(en.EmailInvalido):
        en.validar_e_normalizar(valor)


# --------------------------------------------------------------- schemas
def test_schemas_normalizam_depois_do_emailstr():
    assert ClientCreate(usuario="F", email=EMAIL, senha="x", confirmar_senha="x").email == NORM
    assert ClientLogin(email=EMAIL, senha="x").email == NORM
    assert ForgotPasswordRequest(email=EMAIL).email == NORM
    assert BarbeiroCreate(nome="Joao", email=EMAIL, senha="x", confirmar_senha="x").email == NORM


@pytest.mark.parametrize("valor", ["invalido", "a@", " ", "x@ex.com."])
def test_schemas_preservam_validacao_de_formato(valor):
    for fabricar in (lambda: ClientLogin(email=valor, senha="x"),
                     lambda: ForgotPasswordRequest(email=valor),
                     lambda: ClientCreate(usuario="F", email=valor, senha="x", confirmar_senha="x"),
                     lambda: BarbeiroCreate(nome="Joao", email=valor, senha="x", confirmar_senha="x")):
        with pytest.raises(ValidationError):
            fabricar()


def test_schemas_nao_alteram_senha_nem_outros_campos():
    c = ClientCreate(usuario=" Fulano ", email=EMAIL, senha=" Ab C ", confirmar_senha=" Ab C ")
    assert (c.usuario, c.senha, c.confirmar_senha) == (" Fulano ", " Ab C ", " Ab C ")


def test_cadastro_e_login_com_capitalizacoes_diferentes_resolvem_o_mesmo_usuario():
    # TC-AUT-005: o valor gravado (cadastro) e o consultado (login) coincidem.
    clientes = Colecao(unico_email=True)
    cad = ClientCreate(usuario="F", email="Fulano@Exemplo.com", senha="x", confirmar_senha="x")
    clientes.insert_one({"email": cad.email, "senha": "hash"})
    login = ClientLogin(email="fulano@exemplo.com", senha="x")
    assert clientes.find_one({"email": login.email}) is not None
    # TC-AUT-006: outra capitalização colide no índice único.
    dup = ClientCreate(usuario="G", email="FULANO@exemplo.com", senha="x", confirmar_senha="x")
    with pytest.raises(DuplicateKeyError) as e:
        clientes.insert_one({"email": dup.email})
    assert en.duplicidade_de_email(e.value)
    assert len(clientes.docs) == 1


# jwt_config entra no conjunto porque guarda em lru_cache as configurações lidas
# da SECRET_KEY temporária: sem isso, o módulo e o cache sobreviveriam ao teste.
MODULOS_RESET = ("app.utils.password_reset", "app.utils.jwt_handler", "app.utils.jwt_config")
_AUSENTE = object()


def _instantaneo_modulos(nomes):
    """Entrada em sys.modules e atributo no módulo-pai de cada nome, como estão agora."""
    estado = {}
    for nome in nomes:
        pai_nome, _, filho = nome.rpartition(".")
        pai = sys.modules.get(pai_nome) if pai_nome else None
        estado[nome] = (sys.modules.get(nome, _AUSENTE), pai, filho,
                        _AUSENTE if pai is None else getattr(pai, filho, _AUSENTE))
    return estado


def _restaurar_modulos(estado):
    """Devolve sys.modules e os atributos dos pais exatamente ao estado registrado.

    Todos os itens são tentados mesmo que algum falhe; a primeira falha é relançada.
    O pai atual também é tratado quando difere do registrado (pai reimportado).
    """
    erro = None
    for nome, (modulo, pai, filho, atributo) in reversed(list(estado.items())):
        try:
            if modulo is _AUSENTE:
                sys.modules.pop(nome, None)
            else:
                sys.modules[nome] = modulo
            pai_nome = nome.rpartition(".")[0]
            atual = sys.modules.get(pai_nome) if pai_nome else None
            for alvo in {id(p): p for p in (pai, atual) if p is not None}.values():
                if atributo is _AUSENTE:
                    if filho in vars(alvo):
                        delattr(alvo, filho)
                else:
                    setattr(alvo, filho, atributo)
        except BaseException as exc:  # noqa: BLE001 — segue restaurando os demais
            erro = erro or exc
    if erro is not None:
        raise erro


@contextlib.contextmanager
def _modulos_isolados(nomes):
    """Remove os módulos e restaura exatamente o estado anterior, mesmo com falha.

    Restaura as entradas de sys.modules e os atributos correspondentes nos
    módulos-pai (que o import define), preservando as referências anteriores.
    """
    estado = _instantaneo_modulos(nomes)
    try:
        for nome in nomes:
            sys.modules.pop(nome, None)
        yield
    finally:
        _restaurar_modulos(estado)


@contextlib.contextmanager
def _password_reset_temporario():
    """password_reset importado com SECRET_KEY temporária; ambiente e módulos restaurados."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("SECRET_KEY", secrets.token_urlsafe(48))
        with _modulos_isolados(MODULOS_RESET):
            yield importlib.import_module("app.utils.password_reset")


@pytest.fixture
def password_reset_isolado():
    """password_reset com SECRET_KEY temporária, sys.modules e módulos-pai restaurados."""
    with _password_reset_temporario() as modulo:
        yield modulo


def test_isolamento_restaura_modulos_mesmo_com_falha():
    sentinela = object()
    sys.modules["_a02_sentinela"] = sentinela
    try:
        with pytest.raises(AssertionError):
            with _modulos_isolados(("_a02_sentinela", "_a02_ausente")):
                sys.modules["_a02_ausente"] = object()
                assert "_a02_sentinela" not in sys.modules
                assert False, "falha simulada"
        assert sys.modules["_a02_sentinela"] is sentinela
        assert "_a02_ausente" not in sys.modules
    finally:
        sys.modules.pop("_a02_sentinela", None)


@contextlib.contextmanager
def _pacote_sintetico():
    """Pacote fictício _a02_pkg com filho existente (existe) e nome livre (novo)."""
    import types
    pai = types.ModuleType("_a02_pkg")
    existe = types.ModuleType("_a02_pkg.existe")
    pai.existe = existe
    sys.modules["_a02_pkg"] = pai
    sys.modules["_a02_pkg.existe"] = existe
    try:
        yield pai, existe
    finally:
        for nome in ("_a02_pkg", "_a02_pkg.existe", "_a02_pkg.novo"):
            sys.modules.pop(nome, None)


def _simular_import(pai, filho):
    import types
    modulo = types.ModuleType(f"{pai.__name__}.{filho}")
    sys.modules[modulo.__name__] = modulo
    setattr(pai, filho, modulo)          # o que o sistema de import faz no pai
    return modulo


@pytest.mark.parametrize("falha", [AssertionError("falha de asserção simulada"),
                                   RuntimeError("exceção simulada")],
                         ids=["assercao", "excecao"])
def test_isolamento_restaura_atributos_dos_pais_mesmo_com_falha(falha):
    with _pacote_sintetico() as (pai, existe):
        with pytest.raises(type(falha)):
            with _modulos_isolados(("_a02_pkg.existe", "_a02_pkg.novo")):
                assert "_a02_pkg.existe" not in sys.modules
                assert _simular_import(pai, "existe") is not existe
                _simular_import(pai, "novo")
                raise falha
        assert sys.modules["_a02_pkg.existe"] is existe     # referência anterior preservada
        assert pai.existe is existe                         # atributo do pai restaurado
        assert "_a02_pkg.novo" not in sys.modules            # ausente antes, ausente depois
        assert "novo" not in vars(pai)


def test_isolamento_restaura_pai_reimportado_dentro_do_contexto():
    import types
    with _pacote_sintetico() as (pai, existe):
        with _modulos_isolados(("_a02_pkg.existe",)):
            novo_pai = types.ModuleType("_a02_pkg")
            sys.modules["_a02_pkg"] = novo_pai
            _simular_import(novo_pai, "existe")
        assert pai.existe is existe
        assert novo_pai.existe is existe
        assert sys.modules["_a02_pkg.existe"] is existe


def test_isolamento_continua_restaurando_quando_um_item_falha():
    import types

    class PaiRecusaAtributo(types.ModuleType):
        def __setattr__(self, nome, valor):
            if nome == "travado" and "travado" in vars(self):
                raise RuntimeError("setattr recusado")
            super().__setattr__(nome, valor)

    with _pacote_sintetico() as (pai, existe):
        rigido = PaiRecusaAtributo("_a02_rigido")
        rigido.travado = types.ModuleType("_a02_rigido.travado")
        sys.modules["_a02_rigido"] = rigido
        sys.modules["_a02_rigido.travado"] = rigido.travado
        try:
            with pytest.raises(RuntimeError, match="setattr recusado"):
                with _modulos_isolados(("_a02_pkg.existe", "_a02_rigido.travado")):
                    _simular_import(pai, "existe")
            assert pai.existe is existe          # o item que não falhou foi restaurado
            assert sys.modules["_a02_pkg.existe"] is existe
        finally:
            sys.modules.pop("_a02_rigido", None)
            sys.modules.pop("_a02_rigido.travado", None)


def _estado_real():
    return {nome: (sys.modules.get(nome, _AUSENTE),
                   getattr(sys.modules.get("app.utils"), nome.rpartition(".")[2], _AUSENTE))
            for nome in MODULOS_RESET}


@pytest.mark.parametrize("falhar", [False, True], ids=["normal", "com-falha"])
def test_password_reset_temporario_restaura_modulos_pais_e_secret_key(falhar):
    import os
    import app.utils  # noqa: F401 — o pai precisa existir para comparar atributos
    antes = _estado_real()
    chave_antes = os.environ.get("SECRET_KEY", _AUSENTE)
    usados = {}
    with contextlib.suppress(RuntimeError):
        with _password_reset_temporario() as modulo:
            usados["password_reset"] = modulo
            usados["chave"] = os.environ["SECRET_KEY"]
            assert usados["chave"] != chave_antes
            clientes = Colecao()
            clientes.inserir(email=NORM)           # usuário existe: o token é gerado
            modulo.solicitar_redefinicao(NORM, clientes, lambda dest, link: None,
                                         environ={"FRONTEND_URL": "https://exemplo.invalid"})
            usados["jwt_config"] = sys.modules["app.utils.jwt_config"]
            assert usados["jwt_config"].get_jwt_settings.cache_info().currsize == 1
            if falhar:
                raise RuntimeError("falha simulada")
    assert _estado_real() == antes
    assert os.environ.get("SECRET_KEY", _AUSENTE) == chave_antes
    pai = sys.modules["app.utils"]
    for nome, objeto in (("password_reset", usados["password_reset"]),
                         ("jwt_config", usados["jwt_config"])):
        assert getattr(pai, nome, None) is not objeto            # nada do contexto sobrevive
        assert sys.modules.get(f"app.utils.{nome}") is not objeto


def test_recuperacao_de_senha_com_maiusculas_encontra_o_usuario(password_reset_isolado):
    solicitar_redefinicao = password_reset_isolado.solicitar_redefinicao
    clientes = Colecao()
    clientes.inserir(email=NORM)
    enviados = []
    resp = solicitar_redefinicao(ForgotPasswordRequest(email=EMAIL).email, clientes,
                                 lambda dest, link: enviados.append(dest),
                                 environ={"FRONTEND_URL": "https://exemplo.invalid"})
    assert enviados == [NORM]
    assert NORM not in json.dumps(resp)


# --------------------------------------------------------------- DuplicateKeyError
@pytest.mark.parametrize("detalhes,esperado", [
    ({"keyPattern": {"email": 1}}, True),
    ({"keyPattern": {"cliente_id": 1}}, False),
    ({"keyPattern": {"email": 1, "outro": 1}}, False),
    ({"errmsg": f"E11000 duplicate key error index: {en.INDICE_EMAIL} dup key"}, True),
    ({"errmsg": "E11000 duplicate key error index: _id_"}, False),
    ({}, False),
    (None, False),
])
def test_duplicidade_identificada_pelo_indice_violado(detalhes, esperado):
    assert en.duplicidade_de_email(DuplicateKeyError("E11000", 11000, detalhes)) is esperado


def _func(arquivo, nome):
    arvore = ast.parse((APP / arquivo).read_text(encoding="utf-8"))
    return next(n for n in ast.walk(arvore) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == nome)


@pytest.mark.parametrize("arquivo,funcao,mensagem", [
    ("routes/client_routes.py", "criar_cliente", "Email já cadastrado"),
    ("routes/barbeiro_routes.py", "criar_barbeiro", "Este e-mail já está cadastrado."),
])
def test_rotas_de_cadastro_mapeiam_duplicidade_preservando_400(arquivo, funcao, mensagem):
    fonte = ast.unparse(_func(arquivo, funcao))
    assert "except DuplicateKeyError as erro" in fonte
    assert "duplicidade_de_email(erro)" in fonte
    assert f"status_code=400, detail='{mensagem}'" in fonte.replace("\n", "")
    assert "MSG_DUPLICIDADE_GENERICA" in fonte                 # índice desconhecido: 409 genérico
    assert "str(erro)" not in fonte and "keyValue" not in fonte


# --------------------------------------------------------------- Google
def _idinfo(**kw):
    # Google Identity: o sub passou a ser obrigatório (identidade estável); valor sintético.
    base = {"email": EMAIL, "email_verified": True, "name": "Fulano", "sub": "sub-sintetico-0001"}
    base.update(kw)
    return base


@pytest.mark.parametrize("idinfo", [
    _idinfo(email_verified=False),
    {k: v for k, v in _idinfo().items() if k != "email_verified"},
    _idinfo(email_verified="true"),
    _idinfo(email_verified=1),
    _idinfo(email="nao-e-email"),
    _idinfo(email=None),
    None,
])
def test_google_recusa_nao_verificado_ou_invalido_sem_gravar(idinfo):
    users = Colecao()
    with pytest.raises(lg.ErroLoginGoogle) as e:
        lg.resolver_usuario_google(idinfo, users)
    assert e.value.status_code == 400 and e.value.detail == lg.MSG_EMAIL_NAO_VERIFICADO
    assert users.escritas == [] and users.docs == []


def test_google_cria_usuario_normalizado():
    users = Colecao()
    user = lg.resolver_usuario_google(_idinfo(), users)
    assert user["email"] == NORM and user["google_auth"] is True and user["role"] == "cliente"
    assert "senha" not in user


def test_google_reutiliza_somente_conta_vinculada_pelo_sub():
    # Antes: conta Google legada (google_auth, sem google_sub) era reutilizada pelo e-mail.
    # Agora (D-G2): conflito genérico, documento intacto; conta com google_sub igual é reutilizada.
    users = Colecao()
    users.inserir(email=NORM, google_auth=True, role="cliente")
    antes = copy.deepcopy(users.docs)
    with pytest.raises(lg.ErroLoginGoogle) as e:
        lg.resolver_usuario_google(_idinfo(), users)
    assert e.value.status_code == 409 and e.value.detail == lg.MSG_CONFLITO
    assert users.docs == antes and users.escritas == []
    vinculada = Colecao()
    existente = vinculada.inserir(email=NORM, google_auth=True, role="cliente", google_sub=_idinfo()["sub"])
    assert lg.resolver_usuario_google(_idinfo(), vinculada)["_id"] == existente["_id"]
    assert vinculada.escritas == []


def test_google_nao_associa_conta_convencional_mesmo_com_email_identico():
    # Antes: conta convencional com e-mail idêntico era associada automaticamente (G-01).
    # Agora (D-G1): conflito genérico, sem escrita, documento e senha preservados.
    users = Colecao()
    conta = users.inserir(email=NORM, senha="hash", role="cliente")
    antes = copy.deepcopy(users.docs)
    with pytest.raises(lg.ErroLoginGoogle) as e:
        lg.resolver_usuario_google(_idinfo(email=NORM), users)
    assert e.value.status_code == 409 and e.value.detail == lg.MSG_CONFLITO
    assert users.docs == antes and users.escritas == [] and conta["senha"] == "hash"


def test_google_nao_vincula_por_coincidencia_apenas_apos_normalizacao():
    users = Colecao()
    conta = users.inserir(email=NORM, senha="hash", role="admin")
    antes = copy.deepcopy(users.docs)
    with pytest.raises(lg.ErroLoginGoogle) as e:
        lg.resolver_usuario_google(_idinfo(email=EMAIL), users)
    assert e.value.status_code == 409 and e.value.detail == lg.MSG_CONFLITO
    assert users.docs == antes and users.escritas == [] and conta["role"] == "admin"


def test_google_conflito_concorrente_responde_409_generico_sem_dados(caplog):
    users = Colecao(unico_email=True)

    def corrida(filtro, projecao=None):  # outra requisição cria o usuário entre a leitura e a inserção
        if not users.docs:
            users.docs.append({"_id": ObjectId(), "email": NORM, "google_auth": True})
        return None
    users.find_one = corrida
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(lg.ErroLoginGoogle) as e:
            lg.resolver_usuario_google(_idinfo(), users)
    assert e.value.status_code == 409 and e.value.detail == lg.MSG_CONFLITO
    assert e.value.__cause__ is None
    assert len(users.docs) == 1
    assert NORM not in caplog.text and "E11000" not in caplog.text


def test_mensagens_do_google_nao_contem_dados():
    for msg in (lg.MSG_CONFLITO, lg.MSG_EMAIL_NAO_VERIFICADO, en.MSG_DUPLICIDADE_GENERICA):
        assert "@" not in msg and "E11000" not in msg


def test_rota_google_usa_resolvedor_e_preserva_httpexception():
    fonte = ast.unparse(_func("routes/auth_routes.py", "google_login"))
    assert "resolver_usuario_google(idinfo, users_collection)" in fonte
    assert "idinfo['email']" not in fonte and "insert_one" not in fonte
    assert fonte.index("except HTTPException") < fonte.index("except Exception")


# --------------------------------------------------------------- migração
def _banco_misto():
    db = Banco()
    c = db["clientes"]
    c.inserir(email=EMAIL, senha="h1", role="cliente", usuario="F")
    c.inserir(email="  Barbeiro@Ex.com ", senha="h2", role="barbeiro")
    c.inserir(email="ja@ex.com", role="admin")
    barbeiro_id = c.docs[1]["_id"]
    db["barbeiros"].inserir(usuario_id=barbeiro_id, nome="B")
    db["desistencias"].inserir(email=EMAIL, cliente_id=c.docs[0]["_id"])
    return db


def test_migracao_importacao_segura_e_sem_url():
    assert not hasattr(mig, "MongoClient")
    assert mig.main(["--banco", "teste_ficticio"], environ={}) == 3


def test_migracao_conferencia_somente_leitura():
    db = _banco_misto()
    antes = copy.deepcopy(dict(db))
    rel = mig.verificar(db)
    assert rel["contagens"]["a_normalizar"] == 2 and rel["contagens"]["normalizados"] == 1
    assert rel["problemas"] == [] and mig.codigo_saida(rel) == 1    # pendente de normalização
    assert all(not col.escritas for col in db.values())
    assert {k: v.docs for k, v in db.items()} == {k: v.docs for k, v in antes.items()}


def test_migracao_aplica_preserva_documentos_e_e_idempotente():
    db = _banco_misto()
    ids = [d["_id"] for d in db["clientes"].docs]
    outros = copy.deepcopy([{k: v for k, v in d.items() if k != "email"} for d in db["clientes"].docs])
    MARCA = lg.MARCA_MIGRACAO
    historico = copy.deepcopy(db["desistencias"].docs)
    barbeiros = copy.deepcopy(db["barbeiros"].docs)

    rel = mig.aplicar(db)
    assert rel["resultado"] == "sucesso" and rel["atualizados"] == 2 and mig.codigo_saida(rel) == 0
    assert [d["email"] for d in db["clientes"].docs] == [NORM, "barbeiro@ex.com", "ja@ex.com"]
    assert [d["_id"] for d in db["clientes"].docs] == ids
    assert [{k: v for k, v in d.items() if k not in ("email", MARCA)} for d in db["clientes"].docs] == outros
    assert [d.get(MARCA) for d in db["clientes"].docs] == [True, True, None]   # só os alterados
    assert db["desistencias"].docs == historico and db["barbeiros"].docs == barbeiros
    assert all(EMAIL not in repr(d) for d in db["clientes"].docs)              # endereço anterior não guardado

    depois = copy.deepcopy(db["clientes"].docs)
    rel2 = mig.aplicar(db)
    assert rel2["resultado"] == "sucesso" and rel2["atualizados"] == 0
    assert db["clientes"].docs == depois                                       # marca preservada
    assert mig.codigo_saida(mig.verificar(db)) == 0


@pytest.mark.parametrize("preparar,codigo", [
    (lambda c: c.inserir(email="FULANO.silva+barba@exemplo.com"), "colisao"),
    (lambda c: c.inserir(role="cliente"), "campo_ausente"),
    (lambda c: c.inserir(email=None), "valor_nulo"),
    (lambda c: c.inserir(email=123), "tipo_inesperado"),
    (lambda c: c.inserir(email="sem arroba"), "formato_invalido"),
])
def test_migracao_aborta_antes_de_alterar(preparar, codigo):
    db = _banco_misto()
    preparar(db["clientes"])
    antes = copy.deepcopy(db["clientes"].docs)
    rel = mig.aplicar(db)
    assert rel["resultado"] == "abortado" and mig.codigo_saida(rel) == 1
    assert codigo in [p["codigo"] for p in rel["problemas"]]
    assert db["clientes"].docs == antes and db["clientes"].escritas == []


def test_migracao_conflito_concorrente_e_parcial():
    db = _banco_misto()

    disparado = []

    def concorrente(col, filtro):  # outra operação altera o primeiro documento antes da atualização
        if not disparado:
            disparado.append(True)
            for d in col.docs:
                if d["_id"] == filtro["_id"]:
                    d["email"] = "alterado@ex.com"
    db["clientes"].antes_update = concorrente
    rel = mig.aplicar(db)
    assert rel["conflitos_concorrentes"] == 1 and rel["atualizados"] == 1
    assert rel["resultado"] == "parcial" and mig.codigo_saida(rel) == 2


def test_migracao_falha_na_escrita_nao_declara_sucesso():
    db = _banco_misto()
    db["clientes"].falhar_update = DuplicateKeyError(f"E11000 {NORM}", 11000, {"keyValue": {"email": NORM}})
    rel = mig.aplicar(db)
    assert rel["resultado"] == "falha" and mig.codigo_saida(rel) == 2
    assert rel["falha"] == {"erro": "DuplicateKeyError", "codigo": 11000}
    assert NORM not in json.dumps(rel, default=str)


def test_relatorios_da_migracao_sem_dados_pessoais():
    db = _banco_misto()
    db["clientes"].inserir(email="FULANO.silva+barba@exemplo.com")
    textos = json.dumps([mig.verificar(db), mig.aplicar(db)], default=str)
    for d in db["clientes"].docs:
        assert str(d["_id"]) not in textos
        assert d["email"].strip().lower() not in textos.lower()


# --------------------------------------------------------------- índice de e-mail
def test_indice_de_email_especificado_sem_filtro_e_com_tres_anteriores():
    especs = {e.nome: e for e in idx.INDICES}
    e = especs[en.INDICE_EMAIL]
    assert (e.colecao, e.chaves, e.opcoes()) == ("clientes", (("email", 1),),
                                                 {"name": en.INDICE_EMAIL, "unique": True})
    assert e.tipos == {"email": "string"} and len(idx.INDICES) == 4


@pytest.mark.parametrize("valores,codigo", [
    (["Fulano@ex.com"], "email_nao_normalizado"),
    ([" a@ex.com"], "email_nao_normalizado"),
    (["sem arroba"], "email_invalido"),
])
def test_indice_de_email_exige_migracao_concluida(valores, codigo):
    db = Banco()
    for v in valores:
        db["clientes"].inserir(email=v)
    problemas = idx.problemas_emails(db)
    assert [p["codigo"] for p in problemas] == [codigo]
    assert all(v.strip().lower() not in json.dumps(problemas).lower() for v in valores)


def test_indice_de_email_sem_pendencias_quando_normalizado():
    db = Banco()
    db["clientes"].inserir(email=NORM)
    db["clientes"].inserir(email="outro@ex.com")
    assert idx.problemas_emails(db) == []


# --------------------------------------------------------------- logs e escopo
def test_modulos_novos_nao_registram_excecao_nem_valores():
    for arquivo in ("utils/email_normalizacao.py", "utils/login_google.py"):
        fonte = (APP / arquivo).read_text(encoding="utf-8")
        assert "exc_info" not in fonte and "logger.exception" not in fonte
        assert "print(" not in fonte



# --------------------------------------------------------------- R08.5.4
def test_canonica_unicode_nfc_idempotente_e_colisao():
    decomposto = "Jose\u0301@Exemplo.com"          # e + acento combinante (NFD)
    composto = "JOS\u00c9@exemplo.com"              # \u00c9 (NFC)
    a, b = en.validar_e_normalizar(decomposto), en.validar_e_normalizar(composto)
    assert a == b == "jos\u00e9@exemplo.com"
    assert en.validar_e_normalizar(a) == a
    assert ClientLogin(email=decomposto, senha="x").email == a          # schema = mesma forma
    assert en.validar_e_normalizar("A.B+c@Ex.com") == "a.b+c@ex.com"
    db = Banco()
    db["clientes"].inserir(email=decomposto)
    db["clientes"].inserir(email=a)
    rel = mig.aplicar(db)
    assert rel["resultado"] == "abortado" and [p["codigo"] for p in rel["problemas"]] == ["colisao"]


def test_forma_canonica_none_para_invalidos():
    assert en.forma_canonica("sem arroba") is None and en.forma_canonica(None) is None


@pytest.mark.parametrize("errmsg", [
    "E11000 duplicate key error collection: b.clientes index: _id_ dup key: { email: \"uniq_email_usuario@x.com\" }",
    "E11000 duplicate key error collection: b.clientes index: outro dup key: { x: \"index: uniq_email_usuario dup key\" }",
    "E11000 uniq_email_usuario",
    "texto sem padrao",
])
def test_classificacao_nao_usa_substring_do_valor(errmsg):
    assert en.duplicidade_de_email(DuplicateKeyError("E11000", 11000, {"errmsg": errmsg})) is False


def test_classificacao_por_nome_extraido_e_keypattern_prioritario():
    ok = f"E11000 duplicate key error collection: b.clientes index: {en.INDICE_EMAIL} dup key: {{ email: 1 }}"
    assert en.duplicidade_de_email(DuplicateKeyError("E11000", 11000, {"errmsg": ok})) is True
    # keyPattern prevalece sobre o texto
    assert en.duplicidade_de_email(DuplicateKeyError("E11000", 11000,
                                   {"keyPattern": {"cliente_id": 1}, "errmsg": ok})) is False


def _cenario_pre_migracao():
    db = Banco()
    conta = db["clientes"].inserir(email="Fulano@Exemplo.com", senha="hash", role="cliente")
    return db, conta


def test_google_antes_e_depois_da_migracao_nao_associa_conta_alterada():
    db, conta = _cenario_pre_migracao()
    users = db["clientes"]
    # Antes: a consulta canônica não encontra a conta com caixa diferente; nenhuma associação.
    assert users.find_one({"email": "fulano@exemplo.com"}) is None
    # Depois da migração a conta coincide exatamente, mas está marcada: 409, nada alterado.
    assert mig.aplicar(db)["resultado"] == "sucesso"
    antes = copy.deepcopy(users.docs)
    with pytest.raises(lg.ErroLoginGoogle) as e:
        lg.resolver_usuario_google(_idinfo(email="fulano@exemplo.com"), users)
    assert e.value.status_code == 409 and e.value.detail == lg.MSG_CONFLITO
    assert users.docs == antes


def test_marca_nao_bloqueia_conta_google_vinculada():
    # Antes: conta Google legada marcada pela migração entrava pelo e-mail.
    # Agora: a marca continua sem bloquear a conta vinculada pelo sub; a legada sem sub recebe 409 (D-G2).
    users = Colecao()
    conta = users.inserir(email=NORM, google_auth=True, role="cliente", google_sub=_idinfo()["sub"],
                          **{lg.MARCA_MIGRACAO: True})
    assert lg.resolver_usuario_google(_idinfo(), users)["_id"] == conta["_id"]
    legada = Colecao()
    legada.inserir(email=NORM, google_auth=True, role="cliente", **{lg.MARCA_MIGRACAO: True})
    with pytest.raises(lg.ErroLoginGoogle) as e:
        lg.resolver_usuario_google(_idinfo(), legada)
    assert e.value.status_code == 409


@pytest.mark.parametrize("role", ["admin", "barbeiro", " Admin ", "BARBEIRO"])
@pytest.mark.parametrize("extra", [{}, {"google_auth": True}, {"google_sub": "outro"}, {"google_sub": ""}])
def test_contas_privilegiadas_sem_identidade_vinculada_sao_recusadas(role, extra):
    users = Colecao()
    users.inserir(email=NORM, senha="hash", role=role, **extra)
    antes = copy.deepcopy(users.docs)
    with pytest.raises(lg.ErroLoginGoogle) as e:
        lg.resolver_usuario_google(_idinfo(email=NORM, sub="sub-123"), users)
    assert e.value.status_code == 409 and users.docs == antes and users.escritas == []


def test_conta_privilegiada_com_sub_vinculado_entra_sem_alteracao():
    users = Colecao()
    conta = users.inserir(email=NORM, role="admin", google_sub="sub-123")
    user = lg.resolver_usuario_google(_idinfo(email=NORM, sub="sub-123"), users)
    assert user["_id"] == conta["_id"] and user["role"] == "admin" and users.escritas == []
    with pytest.raises(lg.ErroLoginGoogle):
        lg.resolver_usuario_google({k: v for k, v in _idinfo(email=NORM).items() if k != "sub"}, users)


def test_create_admin_normaliza_e_trata_duplicidade_sem_executar():
    fonte = (APP.parent / "create_admin.py").read_text(encoding="utf-8")
    arvore = ast.parse(fonte)
    f = next(n for n in ast.walk(arvore) if isinstance(n, ast.FunctionDef) and n.name == "criar_admin")
    corpo = ast.unparse(f)
    assert corpo.index("validar_e_normalizar(email)") < corpo.index("find_one")
    assert "except DuplicateKeyError" in corpo and "'role': 'admin'" in corpo
    assert "print(email" not in corpo and "str(e" not in corpo
