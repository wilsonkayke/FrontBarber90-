"""Limitação de taxa (M-08, RM-F6-08, TC-SEC-016) — testes unitários e estáticos.

Sem banco e sem rede: os contadores usam uma coleção FALSA em memória. A atomicidade do
incremento é SIMULADA por um lock (propriedade que, no sistema real, é garantida pelo servidor
MongoDB); os testes de concorrência aqui provam apenas a lógica do limitador sobre essa
suposição, não a atomicidade operacional do MongoDB.

As rotas não são importadas (trava do conftest): as funções das rotas são extraídas do código
fonte por AST e executadas com dependências falsas, o que exercita a ligação real das rotas
com o limitador.
"""
import ast
import asyncio
import ipaddress
import json
import logging
import threading
import types
from pathlib import Path

import pytest
from fastapi import HTTPException, Request
from pymongo.errors import (
    DuplicateKeyError,
    ExecutionTimeout,
    NetworkTimeout,
    PyMongoError,
    ServerSelectionTimeoutError,
)

from app.schemas.client_schema import (
    ClientCreate,
    ClientLogin,
    ForgotPasswordRequest,
    GoogleLoginRequest,
    ResetPasswordRequest,
)
from app.utils import login_google as lg
from app.utils import password_reset as pr
from app.utils import rate_limit as rl

BACKEND = Path(__file__).resolve().parents[1]
ROTAS = BACKEND / "app" / "routes"
SEGREDO = "segredo-de-teste-ficticio-0123456789-abcdefXYZ"
IP_A = "203.0.113.7"
IP_B = "198.51.100.9"


# --------------------------------------------------------------------------- dublês

class Colecao:
    """Coleção falsa: find_one_and_update ($inc/$setOnInsert/upsert) atômico por lock."""

    def __init__(self):
        self.docs = {}
        self.lock = threading.Lock()
        self.ops = []
        self.falhas = []

    def _falhar(self):
        if self.falhas:
            raise self.falhas.pop(0)

    def find_one_and_update(self, filtro, atualizacao, upsert, return_document, projection):
        self.ops.append(("find_one_and_update", filtro["_id"]))
        self._falhar()
        assert set(atualizacao) == {"$inc", "$setOnInsert"} and upsert is True
        with self.lock:
            doc = self.docs.get(filtro["_id"])
            if doc is None:
                doc = {"_id": filtro["_id"], "n": 0, **atualizacao["$setOnInsert"]}
                self.docs[filtro["_id"]] = doc
            doc["n"] += atualizacao["$inc"]["n"]
            return {"_id": doc["_id"], "n": doc["n"]}

    def find_one(self, filtro, projecao=None):
        self.ops.append(("find_one", filtro["_id"]))
        self._falhar()
        doc = self.docs.get(filtro["_id"])
        return None if doc is None else {"_id": doc["_id"], "n": doc["n"]}

    def __getattr__(self, nome):
        raise AssertionError(f"operação não prevista no armazenamento dos contadores: {nome}")


class Relogio:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


THREADS_DO_LIMITADOR = []


async def em_outra_thread(funcao, *args):
    """Substitui run_in_threadpool nos testes: executa em outra thread e espera o término.
    (O event loop do Windows cria um socket local, bloqueado pela trava do conftest.)"""
    resultado = {}

    def alvo():
        THREADS_DO_LIMITADOR.append(threading.get_ident())
        try:
            resultado["valor"] = funcao(*args)
        except BaseException as erro:  # noqa: BLE001 - repassado ao chamador
            resultado["erro"] = erro
    thread = threading.Thread(target=alvo)
    thread.start()
    thread.join()
    if "erro" in resultado:
        raise resultado["erro"]
    return resultado.get("valor")


def novo_limitador(relogio=None, colecao=None):
    colecao = colecao if colecao is not None else Colecao()
    relogio = relogio or Relogio()
    return rl.criar_limitador(colecao, SEGREDO, relogio, em_outra_thread), colecao, relogio


def nova_protecao(environ=None, relogio=None):
    colecao = Colecao()
    relogio = relogio or Relogio()
    return rl.criar_protecao(colecao, SEGREDO, environ or {}, relogio, em_outra_thread), colecao, relogio


def requisicao(host=IP_A, xff=None):
    cabecalhos = [(b"x-forwarded-for", v.encode("latin-1")) for v in (xff or [])]
    return Request({"type": "http", "method": "POST", "path": "/", "query_string": b"",
                    "headers": cabecalhos, "client": (host, 50000) if host else None})


def regra(nome, valor="v"):
    return [(rl.POLITICAS[nome], "ip", valor)]


def executar(coro):
    """Conduz a corrotina sem event loop; falha se ela tentar suspender."""
    try:
        coro.send(None)
    except StopIteration as fim:
        return fim.value
    coro.close()
    raise AssertionError("corrotina suspensa: não deveria depender de event loop")


# --------------------------------------------------------------------------- políticas

def test_politicas_autorizadas_exatas():
    esperado = {
        "login_ip": (20, 900), "login_par": (5, 900), "google_ip": (20, 900),
        "recuperacao_ip": (10, 3600), "recuperacao_email": (3, 3600),
        "redefinicao_ip": (10, 900), "cadastro_ip_hora": (5, 3600), "cadastro_ip_dia": (20, 86400),
    }
    assert {n: (p.limite, p.janela_segundos) for n, p in rl.POLITICAS.items()} == esperado


@pytest.mark.parametrize("nome", sorted(rl.POLITICAS))
def test_limite_n_aceito_e_n_mais_1_rejeitado(nome):
    lim, _, _ = novo_limitador()
    politica = rl.POLITICAS[nome]
    for _ in range(politica.limite):
        lim.verificar(regra(nome))
    with pytest.raises(rl.LimiteExcedido) as erro:
        lim.verificar(regra(nome))
    assert erro.value.politica == nome


def test_retry_after_em_segundos_ate_o_fim_da_janela():
    relogio = Relogio(900 * 1000 + 100.25)          # 100,25 s dentro da janela de 900 s
    lim, _, _ = novo_limitador(relogio)
    for _ in range(5):
        lim.verificar(regra("login_par"))
    with pytest.raises(rl.LimiteExcedido) as erro:
        lim.verificar(regra("login_par"))
    assert erro.value.retry_after == 800              # ceil(799,75)
    relogio.t = 900 * 1001 - 0.2
    with pytest.raises(rl.LimiteExcedido) as erro:
        lim.verificar(regra("login_par"))
    assert erro.value.retry_after == 1                # mínimo de 1 s


def test_nova_janela_libera_sem_depender_do_ttl():
    relogio = Relogio(900 * 2000)
    lim, colecao, _ = novo_limitador(relogio)
    for _ in range(5):
        lim.verificar(regra("login_par"))
    with pytest.raises(rl.LimiteExcedido):
        lim.verificar(regra("login_par"))
    relogio.t += 900                                  # documento antigo continua presente
    lim.verificar(regra("login_par"))
    assert len(colecao.docs) == 2                     # nada removido; outra janela, outro _id


def test_expira_em_e_o_fim_da_janela_em_utc():
    relogio = Relogio(3600 * 500 + 10)
    lim, colecao, _ = novo_limitador(relogio)
    lim.verificar(regra("recuperacao_ip"))
    (doc,) = colecao.docs.values()
    assert doc["expira_em"].timestamp() == 3600 * 501
    assert doc["expira_em"].utcoffset().total_seconds() == 0


def test_rajada_na_fronteira_documentada_ate_2x_limite():
    relogio = Relogio(900 * 3000 - 1)
    lim, _, _ = novo_limitador(relogio)
    aceitas = 0
    for _ in range(5):
        lim.verificar(regra("login_par"))
        aceitas += 1
    relogio.t += 2                                    # 2 s depois, nova janela
    for _ in range(5):
        lim.verificar(regra("login_par"))
        aceitas += 1
    assert aceitas == 10                              # limitação conhecida da janela fixa


# --------------------------------------------------------------------------- múltiplos limites

def test_rejeicao_por_ip_nao_incrementa_o_par():
    lim, colecao, _ = novo_limitador()
    for i in range(20):
        lim.verificar(rl.regras_login(IP_A, f"u{i}@exemplo.com"))
    antes = dict((k, v["n"]) for k, v in colecao.docs.items())
    with pytest.raises(rl.LimiteExcedido) as erro:
        lim.verificar(rl.regras_login(IP_A, "novo@exemplo.com"))
    assert erro.value.politica == "login_ip"
    depois = dict((k, v["n"]) for k, v in colecao.docs.items())
    novos = set(depois) - set(antes)
    assert not any(k.startswith("login_par:") for k in novos)   # par não criado


def test_rejeicao_pelo_par_mantem_tentativa_contada_no_ip():
    lim, colecao, _ = novo_limitador()
    for _ in range(5):
        lim.verificar(rl.regras_login(IP_A, "a@exemplo.com"))
    with pytest.raises(rl.LimiteExcedido) as erro:
        lim.verificar(rl.regras_login(IP_A, "a@exemplo.com"))
    assert erro.value.politica == "login_par"
    (n_ip,) = [d["n"] for k, d in colecao.docs.items() if k.startswith("login_ip:")]
    assert n_ip == 6


def test_retry_after_cobre_todos_os_limites_esgotados():
    relogio = Relogio(86400 * 100 + 3600 * 5)
    lim, _, _ = novo_limitador(relogio)
    for hora in range(4):                             # 4 horas x 5 = 20 = cota diária
        relogio.t = 86400 * 100 + 3600 * (5 + hora)
        for _ in range(5):
            lim.verificar(rl.regras_cadastro(IP_A))
    with pytest.raises(rl.LimiteExcedido) as erro:    # hora esgotada e dia esgotado
        lim.verificar(rl.regras_cadastro(IP_A))
    assert erro.value.politica == "cadastro_ip_hora"
    assert erro.value.retry_after == 86400 - 3600 * 8  # até o fim do dia, não da hora
    relogio.t += 3600                                  # nova hora, dia ainda esgotado
    with pytest.raises(rl.LimiteExcedido) as erro:
        lim.verificar(rl.regras_cadastro(IP_A))
    assert erro.value.politica == "cadastro_ip_dia"


def test_contagem_de_tentativas_inclui_sucessos_e_nada_e_apagado():
    prot, colecao, _ = nova_protecao()
    login = rota_login(prot, usuarios_validos())
    for _ in range(5):
        executar(login(ClientLogin(email="cli@exemplo.com", senha="senha-certa"), requisicao()))
    with pytest.raises(HTTPException) as erro:
        executar(login(ClientLogin(email="cli@exemplo.com", senha="senha-certa"), requisicao()))
    assert erro.value.status_code == 429
    assert {op for op, _ in colecao.ops} <= {"find_one_and_update", "find_one"}


# --------------------------------------------------------------------------- armazenamento

def test_duplicate_key_no_upsert_repetido_uma_vez():
    lim, colecao, _ = novo_limitador()
    colecao.falhas = [DuplicateKeyError("E11000")]
    lim.verificar(regra("login_ip"))
    assert [op for op, _ in colecao.ops] == ["find_one_and_update", "find_one_and_update"]


def test_duplicate_key_persistente_falha_fechada():
    lim, colecao, _ = novo_limitador()
    colecao.falhas = [DuplicateKeyError("E11000"), DuplicateKeyError("E11000")]
    with pytest.raises(rl.ArmazenamentoIndisponivel):
        lim.verificar(regra("login_ip"))


@pytest.mark.parametrize("excecao", [
    PyMongoError("x"), ServerSelectionTimeoutError("x"), NetworkTimeout("x"),
    ExecutionTimeout("x"), RuntimeError("inesperado"),
])
def test_falha_do_armazenamento_e_fechada_e_sem_detalhes(excecao, caplog):
    lim, colecao, _ = novo_limitador()
    colecao.falhas = [excecao]
    with caplog.at_level(logging.ERROR):
        with pytest.raises(rl.ArmazenamentoIndisponivel) as erro:
            lim.verificar(rl.regras_login(IP_A, "x@exemplo.com"))
    assert erro.value.__cause__ is None and str(erro.value) == ""
    texto = caplog.text
    assert type(excecao).__name__ in texto and IP_A not in texto and "x@exemplo.com" not in texto
    http = rl.erro_http(erro.value)
    assert http.status_code == 503 and http.detail == rl.MSG_INDISPONIVEL and not http.headers


@pytest.mark.parametrize("doc", [{"_id": "x"}, {"_id": "x", "n": "1"}, {"_id": "x", "n": True}, {"_id": "x", "n": 0}])
def test_contador_corrompido_falha_fechada(doc):
    class Corrompida(Colecao):
        def find_one_and_update(self, *a, **k):
            return doc
    lim, _, _ = novo_limitador(colecao=Corrompida())
    with pytest.raises(rl.ArmazenamentoIndisponivel):
        lim.verificar(regra("login_ip"))


def test_falha_na_leitura_do_retry_after_e_fechada():
    lim, colecao, _ = novo_limitador()
    for _ in range(5):
        lim.verificar(rl.regras_cadastro(IP_A))
    colecao.falhas = []

    original = colecao.find_one

    def falha(*a, **k):
        raise NetworkTimeout("x")
    colecao.find_one = falha
    with pytest.raises(rl.ArmazenamentoIndisponivel):
        lim.verificar(rl.regras_cadastro(IP_A))
    colecao.find_one = original


def test_prazo_limitado_nas_operacoes_do_mongo():
    usados = []

    class Contexto:
        def __init__(self, s):
            usados.append(s)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    colecao = Colecao()
    arm = rl.ArmazenamentoMongo(colecao, contexto_prazo=Contexto)
    arm.incrementar("k", None)
    arm.ler("k")
    assert usados == [rl.PRAZO_MONGO_SEGUNDOS] * 2 and 0 < rl.PRAZO_MONGO_SEGUNDOS <= 2
    import pymongo
    assert rl.ArmazenamentoMongo(colecao)._contexto_prazo is pymongo.timeout


def test_verificar_async_executa_fora_da_thread_do_chamador():
    lim, _, _ = novo_limitador()
    THREADS_DO_LIMITADOR.clear()
    executar(lim.verificar_async(regra("login_ip")))
    assert THREADS_DO_LIMITADOR and threading.get_ident() not in THREADS_DO_LIMITADOR


def test_executor_padrao_e_o_threadpool_do_starlette():
    from starlette.concurrency import run_in_threadpool
    lim = rl.criar_limitador(Colecao(), SEGREDO)
    assert lim._executar_em_thread is run_in_threadpool
    prot = rl.criar_protecao(Colecao(), SEGREDO, {})
    assert prot.limitador._executar_em_thread is run_in_threadpool


def test_concorrencia_simulada_nao_excede_capacidade():
    """SIMULAÇÃO (lock na coleção falsa): 50 tentativas simultâneas no mesmo par."""
    lim, _, _ = novo_limitador()
    barreira = threading.Barrier(50)
    resultados = []

    def tentar():
        barreira.wait()
        try:
            lim.verificar(rl.regras_login(IP_A, "alvo@exemplo.com"))
            resultados.append("ok")
        except rl.LimiteExcedido:
            resultados.append("429")
    threads = [threading.Thread(target=tentar) for _ in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert resultados.count("ok") == 5 and resultados.count("429") == 45


# --------------------------------------------------------------------------- privacidade

def test_chave_derivada_e_separacao_de_dominio():
    chave = rl.derivar_chave(SEGREDO)
    assert chave != SEGREDO.encode() and len(chave) == 32
    assert rl.derivar_chave(SEGREDO + "x") != chave
    a = rl.identificador(chave, "login_ip", "ip", IP_A)
    assert a != rl.identificador(chave, "google_ip", "ip", IP_A)
    assert a != rl.identificador(chave, "login_ip", "email", IP_A)
    assert a == rl.identificador(chave, "login_ip", "ip", IP_A)
    for invalido in ("", None, 123):
        with pytest.raises(rl.ConfiguracaoInvalida):
            rl.derivar_chave(invalido)


def test_criar_protecao_sem_segredo_falha():
    with pytest.raises(rl.ConfiguracaoInvalida):
        rl.criar_protecao(Colecao(), "", {})


def test_contadores_nao_guardam_ip_email_senha_nem_token():
    prot, colecao, _ = nova_protecao()
    senha, token, email = "SenhaSecreta#987", "tok.en.ficticio-xyz", "Pessoa.Real@Exemplo.com"
    rotas = rotas_auth(prot, usuarios_validos())
    assert _status(lambda: rotas["login"](ClientLogin(email=email, senha=senha), requisicao("2001:db8:abcd:12::77")))[0] == 400
    assert _status(lambda: rotas["google_login"](GoogleLoginRequest(token=token), requisicao(IP_A)))[0] == 200
    assert _status(lambda: rotas["forgot_password"](ForgotPasswordRequest(email=email), requisicao(IP_A)))[0] == 200
    assert _status(lambda: rotas["reset_password"](ResetPasswordRequest(token=token, nova_senha=senha, confirmar_senha=senha), requisicao(IP_A)))[0] == 200
    assert _status(lambda: rota_cadastro(prot)(ClientCreate(usuario="u", email=email, senha=senha, confirmar_senha=senha), requisicao(IP_B)))[0] == 200
    assert len(colecao.docs) == 8          # login 2, google 1, recuperação 2, redefinição 1, cadastro 2
    despejo = json.dumps([colecao.docs, colecao.ops], default=str).lower()
    for proibido in (IP_A, IP_B, "2001:db8", "pessoa.real", "exemplo.com", senha.lower(), token):
        assert proibido.lower() not in despejo
    for doc in colecao.docs.values():
        assert set(doc) == {"_id", "n", "expira_em"}
        politica, mac, janela = doc["_id"].split(":")
        assert politica in rl.POLITICAS and len(mac) == 64 and janela.isdigit()


def test_logs_do_limitador_so_registram_o_tipo_do_erro():
    arvore = ast.parse((BACKEND / "app" / "utils" / "rate_limit.py").read_text(encoding="utf-8"))
    chamadas = [n for n in ast.walk(arvore) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                and n.func.value.id == "logger"]
    assert chamadas
    for c in chamadas:
        assert len(c.args) == 2 and ast.unparse(c.args[1]) == "type(erro).__name__"


# --------------------------------------------------------------------------- e-mail

def test_variacoes_do_email_usam_o_mesmo_contador_do_par():
    lim, _, _ = novo_limitador()
    for variante in (" Cli@Exemplo.com", "cli@exemplo.com ", "CLI@EXEMPLO.COM", "cli@exemplo.com", "Cli@exemplo.COM"):
        lim.verificar(rl.regras_login(IP_A, variante))
    with pytest.raises(rl.LimiteExcedido):
        lim.verificar(rl.regras_login(IP_A, "\tcli@EXEMPLO.com\n"))


def test_emails_diferentes_no_mesmo_ip_tem_pares_independentes():
    lim, _, _ = novo_limitador()
    for _ in range(5):
        lim.verificar(rl.regras_login(IP_A, "a@exemplo.com"))
    lim.verificar(rl.regras_login(IP_A, "b@exemplo.com"))


def test_sem_bloqueio_global_exclusivamente_por_email():
    prot, _, _ = nova_protecao()
    login = rota_login(prot, usuarios_validos())
    for i in range(40):                               # 40 IPs distintos, mesmo e-mail
        ip = f"192.0.2.{i + 1}"
        for _ in range(5):
            try:
                executar(login(ClientLogin(email="cli@exemplo.com", senha="errada"), requisicao(ip)))
            except HTTPException as erro:
                assert erro.status_code == 400
    # a vítima, a partir do próprio IP, continua podendo entrar
    resposta = executar(login(ClientLogin(email="cli@exemplo.com", senha="senha-certa"), requisicao("192.0.2.250")))
    assert resposta["access_token"] == "token-ficticio"
    # nenhuma política de login usa somente o e-mail como identidade
    tipos_login = [t for _, t, _ in rl.regras_login(IP_A, "a@exemplo.com")]
    assert tipos_login == ["ip", "ip+email"]


# --------------------------------------------------------------------------- IP

@pytest.mark.parametrize("texto,esperado", [
    ("203.0.113.7", "203.0.113.7"),
    (" 203.0.113.7 ", "203.0.113.7"),
    ("203.0.113.7:8080", "203.0.113.7"),
    ("::ffff:203.0.113.7", "203.0.113.7"),
    ("[::ffff:203.0.113.7]:443", "203.0.113.7"),
    ("2001:db8:1:2:3:4:5:6", "2001:db8:1:2::/64"),
    ("[2001:db8:1:2::9]:443", "2001:db8:1:2::/64"),
    ("2001:DB8:1:2::9", "2001:db8:1:2::/64"),
])
def test_enderecos_validos_e_normalizados(texto, esperado):
    assert rl.chave_endereco(rl._interpretar_endereco(texto)) == esperado


@pytest.mark.parametrize("texto", [
    "", " ", "unknown", "abc", "999.1.1.1", "1.2.3", "1.2.3.4:x", "[::1", "[::1]x", "fe80::1%eth0",
    "1.2.3.4, 5.6.7.8", "a" * 70, None, 123, "_hidden", "1.2.3.4:", "::1::2",
])
def test_enderecos_invalidos(texto):
    assert rl._interpretar_endereco(texto) is None


def test_ipv6_agrupado_por_64():
    a = rl.chave_endereco(ipaddress.ip_address("2001:db8:aa:bb::1"))
    b = rl.chave_endereco(ipaddress.ip_address("2001:db8:aa:bb:ffff:ffff:ffff:ffff"))
    c = rl.chave_endereco(ipaddress.ip_address("2001:db8:aa:bc::1"))
    assert a == b != c


def test_ipv4_mapeado_compartilha_o_contador_do_ipv4():
    prot, _, _ = nova_protecao()
    assert prot.ip(requisicao("::ffff:203.0.113.7")) == prot.ip(requisicao("203.0.113.7"))


def test_sem_proxy_configurado_xff_e_ignorado():
    prot, _, _ = nova_protecao({})
    for xff in (["1.1.1.1"], ["1.1.1.1, 2.2.2.2"], ["lixo"], ["1.1.1.1", "2.2.2.2"]):
        assert prot.ip(requisicao(IP_A, xff)) == IP_A


def test_sem_endereco_de_conexao_usa_chave_fixa():
    prot, _, _ = nova_protecao({})
    assert prot.ip(requisicao(None)) == "sem-endereco"


HOPS1 = {"RATE_LIMIT_PROXY_MODE": "hops", "RATE_LIMIT_PROXY_HOPS": "1"}


@pytest.mark.parametrize("xff,esperado", [
    (["198.51.100.9"], "198.51.100.9"),
    (["6.6.6.6, 198.51.100.9"], "198.51.100.9"),            # entrada falsificada à esquerda
    (["6.6.6.6", "198.51.100.9"], "198.51.100.9"),          # cabeçalhos repetidos, ordem preservada
    ([], "10.0.0.1"),                                       # ausente -> conexão
    (["lixo"], "10.0.0.1"),                                 # inválido -> conexão
    (["198.51.100.9, "], "10.0.0.1"),                       # item vazio na posição -> conexão
    (["2001:db8:5:6::1"], "2001:db8:5:6::/64"),
])
def test_proxy_por_saltos(xff, esperado):
    prot, _, _ = nova_protecao(HOPS1)
    assert prot.ip(requisicao("10.0.0.1", xff)) == esperado


def test_proxy_por_dois_saltos_ignora_o_que_o_cliente_escreve():
    prot, _, _ = nova_protecao({"RATE_LIMIT_PROXY_MODE": "hops", "RATE_LIMIT_PROXY_HOPS": "2"})
    assert prot.ip(requisicao("10.0.0.1", ["9.9.9.9, 198.51.100.9, 10.0.0.2"])) == "198.51.100.9"
    assert prot.ip(requisicao("10.0.0.1", ["10.0.0.2"])) == "10.0.0.1"   # lista curta


def test_cliente_nao_escolhe_identidade_variando_o_xff():
    prot, _, _ = nova_protecao(HOPS1)
    chaves = {prot.ip(requisicao("10.0.0.1", [f"{i}.{i}.{i}.{i}, 198.51.100.9"])) for i in range(1, 50)}
    assert chaves == {"198.51.100.9"}


CIDRS = {"RATE_LIMIT_PROXY_MODE": "cidrs", "RATE_LIMIT_TRUSTED_PROXIES": "10.0.0.0/8, fd00::/8"}


@pytest.mark.parametrize("conexao,xff,esperado", [
    ("198.51.100.9", ["6.6.6.6"], "198.51.100.9"),                 # conexão não confiável: XFF ignorado
    ("10.0.0.1", ["6.6.6.6, 198.51.100.9"], "198.51.100.9"),       # primeiro não confiável da direita
    ("10.0.0.1", ["198.51.100.9, 10.0.0.3, 10.0.0.2"], "198.51.100.9"),
    ("10.0.0.1", ["lixo, 10.0.0.2"], "10.0.0.2"),                  # inválido -> último confiável
    ("10.0.0.1", ["10.0.0.3"], "10.0.0.3"),                        # só proxies -> último visto
    ("10.0.0.1", [], "10.0.0.1"),
    ("fd00::1", ["2001:db8:7:8::1"], "2001:db8:7:8::/64"),
    ("::ffff:10.0.0.1", ["198.51.100.9"], "198.51.100.9"),         # conexão mapeada é normalizada
])
def test_proxy_por_redes_confiaveis(conexao, xff, esperado):
    prot, _, _ = nova_protecao(CIDRS)
    assert prot.ip(requisicao(conexao, xff)) == esperado


@pytest.mark.parametrize("env", [
    {"RATE_LIMIT_PROXY_MODE": "todos"},
    {"RATE_LIMIT_PROXY_MODE": "hops"},
    {"RATE_LIMIT_PROXY_MODE": "hops", "RATE_LIMIT_PROXY_HOPS": "0"},
    {"RATE_LIMIT_PROXY_MODE": "hops", "RATE_LIMIT_PROXY_HOPS": "6"},
    {"RATE_LIMIT_PROXY_MODE": "hops", "RATE_LIMIT_PROXY_HOPS": "-1"},
    {"RATE_LIMIT_PROXY_MODE": "cidrs"},
    {"RATE_LIMIT_PROXY_MODE": "cidrs", "RATE_LIMIT_TRUSTED_PROXIES": "0.0.0.0/0"},
    {"RATE_LIMIT_PROXY_MODE": "cidrs", "RATE_LIMIT_TRUSTED_PROXIES": "::/0"},
    {"RATE_LIMIT_PROXY_MODE": "cidrs", "RATE_LIMIT_TRUSTED_PROXIES": "10.0.0.0/8,lixo"},
])
def test_configuracao_de_proxy_invalida_impede_a_inicializacao(env):
    with pytest.raises(rl.ConfiguracaoInvalida):
        rl.criar_protecao(Colecao(), SEGREDO, env)


def test_configuracao_padrao_nao_confia_em_proxy():
    assert rl.ConfigProxy.do_ambiente({}) == rl.ConfigProxy()
    assert rl.ConfigProxy.do_ambiente({"RATE_LIMIT_PROXY_MODE": " NONE "}).modo == "none"


# --------------------------------------------------------------------------- HTTP

def test_resposta_429_generica_com_retry_after():
    http = rl.erro_http(rl.LimiteExcedido("login_par", 123))
    assert http.status_code == 429 and http.detail == rl.MSG_LIMITE
    assert http.headers == {"Retry-After": "123"}
    assert "login" not in http.detail.lower() and "par" not in http.detail.lower()


# --------------------------------------------------------------------------- rotas (AST)

def _extrair(arquivo, nomes, globais):
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    corpo = []
    for no in arvore.body:
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)) and no.name in nomes:
            no.decorator_list = []
            corpo.append(no)
    assert {n.name for n in corpo} == set(nomes)
    exec(compile(ast.Module(body=corpo, type_ignores=[]), str(arquivo), "exec"), globais)
    return {n: globais[n] for n in nomes}


class Usuarios:
    def __init__(self, docs=()):
        self.docs = list(docs)
        self.consultas = 0

    def find_one(self, filtro, *a):
        self.consultas += 1
        return next((d for d in self.docs if d["email"] == filtro.get("email")), None)

    def insert_one(self, doc):
        self.docs.append(doc)
        return types.SimpleNamespace(inserted_id="id-ficticio")


def usuarios_validos():
    return Usuarios([{"_id": "id1", "email": "cli@exemplo.com", "senha": "HASH:senha-certa", "role": "cliente"}])


class Pwd:
    def __init__(self):
        self.verificacoes = 0

    def verify(self, senha, hash_):
        self.verificacoes += 1
        return hash_ == "HASH:" + senha

    def hash(self, senha):
        return "HASH:" + senha


class Chamadas(list):
    def __call__(self, *a, **k):
        self.append(a)
        return self.retorno

    retorno = None


def rotas_auth(prot, usuarios, google_ok=True):
    solicitar = Chamadas()
    solicitar.retorno = {"msg": pr.MENSAGEM_GENERICA}
    redefinir = Chamadas()
    verificacoes = Chamadas()

    async def run_in_threadpool(funcao, *args):
        # Este harness conduz as rotas sem event loop (executar); a execução real em thread
        # separada é verificada em test_google_identity.py.
        return funcao(*args)

    def verificar_token_google(token, client_id):
        # Google Identity: a rota chama o verificador da aplicação (no threadpool); a falha simulada
        # passa pelo mapeamento real de erros (exceção com texto interno -> 401 genérico).
        verificacoes.append(token)
        if not google_ok:
            def falhar(*a):
                raise ValueError("token inválido: detalhe interno 1700000000")
            return lg.verificar_token_google(token, client_id, verificar=falhar, transporte=lambda *a, **k: None)
        return {"email": "cli@exemplo.com", "email_verified": True}

    g = {
        "HTTPException": HTTPException, "Request": Request, "ClientLogin": ClientLogin,
        "GoogleLoginRequest": GoogleLoginRequest, "ForgotPasswordRequest": ForgotPasswordRequest,
        "ResetPasswordRequest": ResetPasswordRequest, "protecao": prot, "users_collection": usuarios,
        "pwd_context": Pwd(), "create_access_token": lambda data: "token-ficticio",
        "MENSAGEM_GENERICA": pr.MENSAGEM_GENERICA, "solicitar_redefinicao": solicitar,
        "send_reset_email": object(), "verificar_token_google": verificar_token_google,
        "run_in_threadpool": run_in_threadpool, "GOOGLE_CLIENT_ID": "123-abc.apps.googleusercontent.com",
        "MSG_GOOGLE_INDISPONIVEL": lg.MSG_INDISPONIVEL, "MSG_FALHA_INTERNA": "falha interna",
        "logger": logging.getLogger("teste.auth_routes"),
        "resolver_usuario_google": lambda idinfo, users: {"_id": "id1", "email": idinfo["email"]},
        "ErroLoginGoogle": lg.ErroLoginGoogle, "redefinir_senha": redefinir,
        "SenhasDivergentes": pr.SenhasDivergentes, "TokenRedefinicaoInvalido": pr.TokenRedefinicaoInvalido,
    }
    rotas = _extrair(ROTAS / "auth_routes.py", ["login", "google_login", "forgot_password", "reset_password"], g)
    rotas.update(_g=g, solicitar=solicitar, redefinir=redefinir, verificacoes=verificacoes)
    return rotas


def rota_login(prot, usuarios):
    return rotas_auth(prot, usuarios)["login"]


def rota_cadastro(prot, usuarios=None):
    usuarios = usuarios if usuarios is not None else Usuarios()
    hashes = Chamadas()
    hashes.retorno = "HASH"
    g = {"HTTPException": HTTPException, "Request": Request, "ClientCreate": ClientCreate,
         "protecao": prot, "clientes_collection": usuarios, "hash_password": hashes,
         "datetime": __import__("datetime").datetime, "DuplicateKeyError": DuplicateKeyError,
         "duplicidade_de_email": lambda e: True, "MSG_DUPLICIDADE_GENERICA": "x"}
    funcao = _extrair(ROTAS / "client_routes.py", ["criar_cliente"], g)["criar_cliente"]
    funcao.hashes = hashes
    funcao.usuarios = usuarios
    return funcao


def _status(chamada):
    try:
        resultado = chamada()
        if asyncio.iscoroutine(resultado):
            resultado = executar(resultado)
        return 200, resultado
    except HTTPException as erro:
        return erro.status_code, erro


def test_login_limita_antes_da_consulta_e_do_bcrypt():
    prot, _, _ = nova_protecao()
    usuarios = usuarios_validos()
    rotas = rotas_auth(prot, usuarios)
    pwd = rotas["_g"]["pwd_context"]
    for _ in range(5):
        assert _status(lambda: rotas["login"](ClientLogin(email="cli@exemplo.com", senha="x"), requisicao()))[0] == 400
    consultas, verificacoes = usuarios.consultas, pwd.verificacoes
    status, erro = _status(lambda: rotas["login"](ClientLogin(email="cli@exemplo.com", senha="senha-certa"), requisicao()))
    assert status == 429 and erro.headers["Retry-After"].isdigit() and erro.detail == rl.MSG_LIMITE
    assert (usuarios.consultas, pwd.verificacoes) == (consultas, verificacoes)


def test_login_20_por_ip_com_emails_diferentes():
    prot, _, _ = nova_protecao()
    rotas = rotas_auth(prot, usuarios_validos())
    for i in range(20):
        assert _status(lambda: rotas["login"](ClientLogin(email=f"u{i}@exemplo.com", senha="x"), requisicao()))[0] == 400
    assert _status(lambda: rotas["login"](ClientLogin(email="cli@exemplo.com", senha="senha-certa"), requisicao()))[0] == 429
    assert _status(lambda: rotas["login"](ClientLogin(email="cli@exemplo.com", senha="senha-certa"), requisicao(IP_B)))[0] == 200


def test_login_preserva_respostas_existentes():
    prot, _, _ = nova_protecao()
    rotas = rotas_auth(prot, usuarios_validos())
    status, erro = _status(lambda: rotas["login"](ClientLogin(email="ninguem@exemplo.com", senha="x"), requisicao()))
    assert (status, erro.detail) == (400, "Email ou senha inválidos")
    status, erro = _status(lambda: rotas["login"](ClientLogin(email="cli@exemplo.com", senha="x"), requisicao(IP_B)))
    assert (status, erro.detail) == (400, "Email ou senha inválidos")
    status, resposta = _status(lambda: rotas["login"](ClientLogin(email="CLI@exemplo.com ", senha="senha-certa"), requisicao("192.0.2.1")))
    assert status == 200 and resposta["access_token"] == "token-ficticio" and resposta["user"]["role"] == "cliente"


def test_google_limita_antes_da_verificacao_do_token():
    prot, _, _ = nova_protecao()
    rotas = rotas_auth(prot, usuarios_validos())
    for _ in range(20):
        assert _status(lambda: rotas["google_login"](GoogleLoginRequest(token="t"), requisicao()))[0] == 200
    assert _status(lambda: rotas["google_login"](GoogleLoginRequest(token="t"), requisicao()))[0] == 429
    assert len(rotas["verificacoes"]) == 20
    assert _status(lambda: rotas["google_login"](GoogleLoginRequest(token="t"), requisicao(IP_B)))[0] == 200


def test_google_token_invalido_responde_401_generico():
    # Antes: 400 com detail=str(e) (texto interno da exceção, PT-05/G-02). Agora: 401 genérico.
    prot, _, _ = nova_protecao()
    rotas = rotas_auth(prot, usuarios_validos(), google_ok=False)
    status, erro = _status(lambda: rotas["google_login"](GoogleLoginRequest(token="t"), requisicao()))
    assert status == 401 and erro.detail == lg.MSG_FALHA_AUTENTICACAO
    assert "detalhe" not in erro.detail and "1700000000" not in erro.detail


def test_recuperacao_limite_por_email_silencioso_sem_envio():
    prot, _, _ = nova_protecao()
    rotas = rotas_auth(prot, usuarios_validos())
    respostas = []
    for ip in (IP_A, IP_B, "192.0.2.1", "192.0.2.2", "192.0.2.3"):
        respostas.append(_status(lambda: rotas["forgot_password"](ForgotPasswordRequest(email="Cli@Exemplo.com"), requisicao(ip))))
    assert all(r == (200, {"msg": pr.MENSAGEM_GENERICA}) for r in respostas)
    assert len(rotas["solicitar"]) == 3                      # no máximo 3 solicitações de envio por hora


def test_recuperacao_email_inexistente_mesma_resposta_generica():
    prot, _, _ = nova_protecao()
    rotas = rotas_auth(prot, Usuarios())
    for _ in range(5):
        assert _status(lambda: rotas["forgot_password"](ForgotPasswordRequest(email="nao.existe@exemplo.com"), requisicao())) \
            == (200, {"msg": pr.MENSAGEM_GENERICA})


def test_recuperacao_limite_por_ip_429():
    prot, _, _ = nova_protecao()
    rotas = rotas_auth(prot, usuarios_validos())
    for i in range(10):
        assert _status(lambda: rotas["forgot_password"](ForgotPasswordRequest(email=f"u{i}@exemplo.com"), requisicao()))[0] == 200
    status, erro = _status(lambda: rotas["forgot_password"](ForgotPasswordRequest(email="z@exemplo.com"), requisicao()))
    assert status == 429 and erro.headers["Retry-After"].isdigit()
    assert len(rotas["solicitar"]) == 10


def test_recuperacao_nova_janela_volta_a_enviar():
    relogio = Relogio(3600 * 700)
    prot, _, _ = nova_protecao(relogio=relogio)
    rotas = rotas_auth(prot, usuarios_validos())
    for _ in range(4):
        executar(rotas["forgot_password"](ForgotPasswordRequest(email="cli@exemplo.com"), requisicao()))
    relogio.t += 3600
    executar(rotas["forgot_password"](ForgotPasswordRequest(email="cli@exemplo.com"), requisicao()))
    assert len(rotas["solicitar"]) == 4


def test_redefinicao_limita_antes_do_token_e_do_hash():
    prot, _, _ = nova_protecao()
    rotas = rotas_auth(prot, usuarios_validos())
    corpo = ResetPasswordRequest(token="t", nova_senha="a", confirmar_senha="a")
    for _ in range(10):
        assert _status(lambda: rotas["reset_password"](corpo, requisicao()))[0] == 200
    assert _status(lambda: rotas["reset_password"](corpo, requisicao()))[0] == 429
    assert len(rotas["redefinir"]) == 10


def test_redefinicao_preserva_respostas_existentes():
    prot, _, _ = nova_protecao()
    rotas = rotas_auth(prot, usuarios_validos())
    corpo = ResetPasswordRequest(token="t", nova_senha="a", confirmar_senha="a")
    for excecao, esperado in ((pr.SenhasDivergentes(), (400, "As senhas não coincidem")),
                              (pr.TokenRedefinicaoInvalido(), (401, "Token inválido ou expirado"))):
        def falhar(*a, excecao=excecao):
            raise excecao
        rotas["_g"]["redefinir_senha"] = falhar
        status, erro = _status(lambda: rotas["reset_password"](corpo, requisicao()))
        assert (status, erro.detail) == esperado


def test_cadastro_limites_por_hora_e_por_dia():
    relogio = Relogio(86400 * 200)
    prot, _, _ = nova_protecao(relogio=relogio)
    cadastro = rota_cadastro(prot)
    seq = iter(range(1000))

    def novo():
        i = next(seq)
        return ClientCreate(usuario="u", email=f"n{i}@exemplo.com", senha="s", confirmar_senha="s")
    for _ in range(5):
        assert _status(lambda: cadastro(novo(), requisicao()))[0] == 200
    consultas = len(cadastro.hashes)
    status, erro = _status(lambda: cadastro(novo(), requisicao()))
    assert status == 429 and int(erro.headers["Retry-After"]) == 3600
    assert len(cadastro.hashes) == consultas                    # hash não executado
    for hora in range(1, 4):
        relogio.t = 86400 * 200 + 3600 * hora
        for _ in range(5):
            assert _status(lambda: cadastro(novo(), requisicao()))[0] == 200
    relogio.t = 86400 * 200 + 3600 * 4
    status, erro = _status(lambda: cadastro(novo(), requisicao()))
    assert status == 429 and int(erro.headers["Retry-After"]) == 86400 - 3600 * 4
    assert _status(lambda: cadastro(novo(), requisicao(IP_B)))[0] == 200


def test_cadastro_preserva_email_duplicado():
    prot, _, _ = nova_protecao()
    cadastro = rota_cadastro(prot, Usuarios([{"email": "cli@exemplo.com"}]))
    status, erro = _status(lambda: cadastro(ClientCreate(usuario="u", email="cli@exemplo.com", senha="s", confirmar_senha="s"), requisicao()))
    assert (status, erro.detail) == (400, "Email já cadastrado")


@pytest.mark.parametrize("rota", ["login", "google_login", "forgot_password", "reset_password", "cadastro"])
def test_armazenamento_indisponivel_503_sem_executar_a_rota(rota):
    prot, colecao, _ = nova_protecao()
    colecao.falhas = [ServerSelectionTimeoutError("detalhe interno mongodb://host")]
    usuarios = usuarios_validos()
    rotas = rotas_auth(prot, usuarios)
    cadastro = rota_cadastro(prot, usuarios)
    chamadas = {
        "login": lambda: rotas["login"](ClientLogin(email="cli@exemplo.com", senha="senha-certa"), requisicao()),
        "google_login": lambda: rotas["google_login"](GoogleLoginRequest(token="t"), requisicao()),
        "forgot_password": lambda: rotas["forgot_password"](ForgotPasswordRequest(email="cli@exemplo.com"), requisicao()),
        "reset_password": lambda: rotas["reset_password"](ResetPasswordRequest(token="t", nova_senha="a", confirmar_senha="a"), requisicao()),
        "cadastro": lambda: cadastro(ClientCreate(usuario="u", email="n@exemplo.com", senha="s", confirmar_senha="s"), requisicao()),
    }
    status, erro = _status(chamadas[rota])
    assert status == 503 and erro.detail == rl.MSG_INDISPONIVEL and "mongodb" not in str(erro.detail)
    assert usuarios.consultas == 0 and not rotas["solicitar"] and not rotas["redefinir"] and not rotas["verificacoes"]
    assert not cadastro.hashes


def test_recuperacao_falha_no_contador_do_email_e_503_sem_envio():
    prot, colecao, _ = nova_protecao()
    rotas = rotas_auth(prot, usuarios_validos())
    original = colecao.find_one_and_update
    chamadas = []

    def segunda_falha(*a, **k):
        chamadas.append(1)
        if len(chamadas) >= 2:
            raise NetworkTimeout("x")
        return original(*a, **k)
    colecao.find_one_and_update = segunda_falha
    status, _ = _status(lambda: rotas["forgot_password"](ForgotPasswordRequest(email="cli@exemplo.com"), requisicao()))
    assert status == 503 and not rotas["solicitar"]


# --------------------------------------------------------------------------- estáticos

AUTORIZADAS = {
    ("auth_routes.py", "login"): "login",
    ("auth_routes.py", "google_login"): "google",
    ("auth_routes.py", "forgot_password"): "recuperacao",
    ("auth_routes.py", "reset_password"): "redefinicao",
    ("client_routes.py", "criar_cliente"): "cadastro",
}


def _funcoes(arquivo):
    arvore = ast.parse((ROTAS / arquivo).read_text(encoding="utf-8"))
    return arvore, {n.name: n for n in arvore.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


@pytest.mark.parametrize("arquivo,funcao", sorted(AUTORIZADAS))
def test_rota_autorizada_chama_o_limitador_como_primeira_instrucao(arquivo, funcao):
    _, funcoes = _funcoes(arquivo)
    no = funcoes[funcao]
    primeira = no.body[0]
    texto = ast.unparse(primeira)
    assert f"protecao.{AUTORIZADAS[(arquivo, funcao)]}(request" in texto
    assert any(a.arg == "request" and ast.unparse(a.annotation) == "Request" for a in no.args.args)
    if isinstance(no, ast.AsyncFunctionDef):
        assert "await protecao." in texto                    # assíncrono -> threadpool


def test_rotas_autorizadas_tem_decorador_post_esperado():
    esperado = {"login": "/login", "google_login": "/google", "forgot_password": "/forgot-password",
                "reset_password": "/reset-password", "criar_cliente": "/"}
    for (arquivo, funcao) in AUTORIZADAS:
        _, funcoes = _funcoes(arquivo)
        (dec,) = funcoes[funcao].decorator_list
        assert ast.unparse(dec) == f"router.post({esperado[funcao]!r})"


@pytest.mark.parametrize("arquivo", ["auth_routes.py", "client_routes.py"])
def test_protecao_criada_na_importacao_com_colecao_dedicada_e_segredo_validado(arquivo):
    arvore, _ = _funcoes(arquivo)
    atribuicoes = [ast.unparse(n) for n in arvore.body if isinstance(n, ast.Assign)
                   and ast.unparse(n.targets[0]) == "protecao"]
    assert atribuicoes == ["protecao = criar_protecao(db[COLECAO_LIMITES], get_jwt_settings().secret_key)"]


def test_sem_limites_em_agendamentos_e_websockets_nesta_etapa():
    for arquivo in ROTAS.glob("*.py"):
        if arquivo.name in ("auth_routes.py", "client_routes.py"):
            continue
        assert "rate_limit" not in arquivo.read_text(encoding="utf-8")
    _, funcoes = _funcoes("client_routes.py")
    usos = [nome for nome, no in funcoes.items() if "protecao." in ast.unparse(no)]
    assert usos == ["criar_cliente"]
    _, funcoes = _funcoes("auth_routes.py")
    usos = sorted(nome for nome, no in funcoes.items() if "protecao." in ast.unparse(no))
    assert usos == ["forgot_password", "google_login", "login", "reset_password"]


def test_cors_expoe_retry_after():
    texto = (BACKEND / "app" / "main.py").read_text(encoding="utf-8")
    assert 'expose_headers=["Retry-After"]' in texto


def test_limitador_nao_usa_transacoes_nem_sessoes():
    texto = (BACKEND / "app" / "utils" / "rate_limit.py").read_text(encoding="utf-8")
    for termo in ("start_session", "start_transaction", "with_transaction", "session="):
        assert termo not in texto


# --------------------------------------------------------------------------- índice TTL

from scripts import indice_ttl_limites as ttl  # noqa: E402  (não conecta na importação)


class ColecaoIndices:
    def __init__(self, indices=None):
        self.indices = dict(indices or {"_id_": {"v": 2, "key": [("_id", 1)]}})
        self.chamadas = []

    def index_information(self):
        self.chamadas.append("index_information")
        return dict(self.indices)

    def estimated_document_count(self):
        self.chamadas.append("estimated_document_count")
        return 7

    def create_index(self, chaves, **opcoes):
        self.chamadas.append(("create_index", tuple(chaves), tuple(sorted(opcoes.items()))))
        self.indices[opcoes["name"]] = {"v": 2, "key": list(chaves), "expireAfterSeconds": opcoes["expireAfterSeconds"]}

    def __getattr__(self, nome):
        raise AssertionError(f"operação proibida no script TTL: {nome}")


class BancoIndices(dict):
    def __missing__(self, nome):
        assert nome == rl.COLECAO_LIMITES, nome
        self[nome] = ColecaoIndices()
        return self[nome]


class Cliente:
    def __init__(self, banco):
        self.banco = banco
        self.fechado = False

    def __getitem__(self, nome):
        return self.banco

    def close(self):
        self.fechado = True


CONFORME = {"v": 2, "key": [("expira_em", 1)], "expireAfterSeconds": 0}


@pytest.mark.parametrize("indices,estado", [
    ({}, "ausente"),
    ({"ttl_expira_em": CONFORME}, "conforme"),
    ({"ttl_expira_em": {**CONFORME, "expireAfterSeconds": 60}}, "divergente"),
    ({"ttl_expira_em": {**CONFORME, "expireAfterSeconds": True}}, "divergente"),
    ({"ttl_expira_em": {"v": 2, "key": [("expira_em", 1)]}}, "divergente"),
    ({"ttl_expira_em": {**CONFORME, "key": [("outro", 1)]}}, "divergente"),
    ({"outro_nome": CONFORME}, "divergente"),
    ({"ttl_expira_em": {**CONFORME, "partialFilterExpression": {"n": 1}}}, "divergente"),
    ({"ttl_expira_em": {**CONFORME, "sparse": True}}, "divergente"),
])
def test_ttl_situacao(indices, estado):
    base = {"_id_": {"v": 2, "key": [("_id", 1)]}}
    assert ttl.situacao({**base, **indices})[0] == estado


def _rodar(argv, banco, env=None):
    clientes = []

    def fabrica(url):
        clientes.append(url)
        return Cliente(banco)
    codigo = ttl.main(argv, environ={"MONGO_URL": "mongodb://ficticio"} if env is None else env, cliente_fabrica=fabrica)
    return codigo, clientes


def test_ttl_inspecao_nao_altera(capsys):
    banco = BancoIndices()
    codigo, _ = _rodar(["--banco", "teste"], banco)
    assert codigo == 1
    assert all(c in ("index_information", "estimated_document_count") for c in banco[rl.COLECAO_LIMITES].chamadas)
    saida = capsys.readouterr().out
    assert "ficticio" not in saida and '"estado": "ausente"' in saida


def test_ttl_aplicacao_exige_confirmacao_explicita():
    banco = BancoIndices()
    for argv in (["--banco", "t", "--aplicar"], ["--banco", "t", "--aplicar", "--confirmar-colecao", "clientes"]):
        codigo, clientes = _rodar(argv, banco)
        assert codigo == 3 and clientes == []


def test_ttl_aplicacao_cria_uma_vez_e_e_idempotente():
    banco = BancoIndices()
    argv = ["--banco", "t", "--aplicar", "--confirmar-colecao", "limites_taxa"]
    assert _rodar(argv, banco)[0] == 0
    assert _rodar(argv, banco)[0] == 0
    criacoes = [c for c in banco[rl.COLECAO_LIMITES].chamadas if isinstance(c, tuple)]
    assert criacoes == [("create_index", (("expira_em", 1),), (("expireAfterSeconds", 0), ("name", "ttl_expira_em")))]
    assert _rodar(["--banco", "t"], banco)[0] == 0


def test_ttl_divergente_aborta_sem_criar():
    banco = BancoIndices()
    banco[rl.COLECAO_LIMITES] = ColecaoIndices({"ttl_expira_em": {**CONFORME, "expireAfterSeconds": 30}})
    codigo, _ = _rodar(["--banco", "t", "--aplicar", "--confirmar-colecao", "limites_taxa"], banco)
    assert codigo == 1
    assert not [c for c in banco[rl.COLECAO_LIMITES].chamadas if isinstance(c, tuple)]


def test_ttl_falha_na_criacao_codigo_2():
    banco = BancoIndices()
    colecao = banco[rl.COLECAO_LIMITES]

    def falha(*a, **k):
        raise PyMongoError("detalhe")
    colecao.create_index = falha
    assert _rodar(["--banco", "t", "--aplicar", "--confirmar-colecao", "limites_taxa"], banco)[0] == 2


def test_ttl_sem_url_e_banco_obrigatorio(capsys):
    assert _rodar(["--banco", "t"], BancoIndices(), env={})[0] == 3
    with pytest.raises(SystemExit):
        _rodar([], BancoIndices())


def test_ttl_so_opera_na_colecao_dos_contadores():
    banco = BancoIndices()
    _rodar(["--banco", "t", "--aplicar", "--confirmar-colecao", "limites_taxa"], banco)
    assert set(banco) == {rl.COLECAO_LIMITES}


def test_ttl_script_nao_importa_nem_altera_o_script_de_integridade():
    arvore = ast.parse((BACKEND / "scripts" / "indice_ttl_limites.py").read_text(encoding="utf-8"))
    importados = {a.name for n in ast.walk(arvore) if isinstance(n, ast.Import) for a in n.names}
    importados |= {n.module for n in ast.walk(arvore) if isinstance(n, ast.ImportFrom)}
    assert not any("indices_integridade" in (m or "") for m in importados)
    metodos = {n.func.attr for n in ast.walk(arvore) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not {m for m in metodos if m.startswith(("drop", "delete", "update", "insert", "replace", "remove", "rename"))}
    assert {"create_index", "index_information", "estimated_document_count"} <= metodos
