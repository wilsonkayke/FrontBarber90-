"""Testes da R08.4.2 (C-01, A-03, A-04) — unitários e estáticos, sem banco, sem rede e sem routers.

A lógica transacional (app.utils.desistencia, app.utils.agendamento_criacao) e o script de índices
(scripts.indices_integridade) são exercitados com um armazenamento FALSO em memória que imita o
essencial do MongoDB: instantâneo por transação, commit/abort, conflito de escrita (WriteConflict com
rótulo TransientTransactionError) e índices únicos parciais. Isso comprova a lógica, não o
comportamento do MongoDB real (validação integrada pendente). As rotas e o frontend não são
importados nem executados (trava do conftest / sem Vitest): são verificados por análise estática.
"""

import ast
import copy
import importlib
import io
import json
import logging
import re
import sys
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from bson import ObjectId
from pymongo.errors import DuplicateKeyError, OperationFailure, PyMongoError

BACKEND = Path(__file__).resolve().parents[1]
APP = BACKEND / "app"
FRONT = BACKEND.parent / "frontend" / "src"

desistencia = importlib.import_module("app.utils.desistencia")
criacao = importlib.import_module("app.utils.agendamento_criacao")

AGORA = datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc)
EMAIL = "cliente.sigiloso@example.com"


# ====================================================================== armazenamento falso
def _tipo_bson(v):
    if v is None:
        return "null"
    if isinstance(v, ObjectId):
        return "objectId"
    if isinstance(v, datetime):
        return "date"
    if isinstance(v, str):
        return "string"
    if isinstance(v, (int, float)):
        return "number"
    return "outro"


_AUSENTE = object()


def _casa_valor(valor, cond):
    if isinstance(cond, dict) and cond and all(k.startswith("$") for k in cond):
        for op, arg in cond.items():
            if op == "$in" and not (valor is not _AUSENTE and valor in arg):
                return False
            if op == "$nin" and (valor is not _AUSENTE and valor in arg):
                return False
            if op == "$ne" and valor == arg:
                return False
            if op == "$eq" and valor != arg:
                return False
            if op == "$exists" and (valor is not _AUSENTE) != bool(arg):
                return False
            if op == "$type":
                tipos = arg if isinstance(arg, list) else [arg]
                if valor is _AUSENTE or _tipo_bson(valor) not in tipos:
                    return False
            if op == "$not" and _casa_valor(valor, arg):
                return False
            if op == "$lte" and not (valor is not _AUSENTE and valor <= arg):
                return False
            if op == "$gt" and not (valor is not _AUSENTE and valor > arg):
                return False
        return True
    return valor is not _AUSENTE and valor == cond


def casa(doc, filtro):
    for chave, cond in filtro.items():
        if chave == "$and":
            if not all(casa(doc, f) for f in cond):
                return False
        elif not _casa_valor(doc.get(chave, _AUSENTE), cond):
            return False
    return True


def _erro_conflito():
    return OperationFailure("WriteConflict", code=112,
                            details={"errorLabels": ["TransientTransactionError"]})


class Store:
    """Estado confirmado + versões por documento (para detectar conflito de escrita)."""

    def __init__(self):
        self.data = {}          # coleção -> {_id: doc}
        self.versoes = {}       # (coleção, _id) -> int
        self.unicos = {}        # coleção -> [(nome, campos, filtro)]
        self.commit_erro = None
        self.commits = 0

    def colecao(self, nome):
        return FakeCollection(self, nome)


class Resultado:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeTxn:
    def __init__(self, store):
        self.store = store
        self.copia = copy.deepcopy(store.data)
        self.versoes = dict(store.versoes)
        self.escritos = set()

    def verificar_conflito(self, col, _id):
        if self.store.versoes.get((col, _id), 0) != self.versoes.get((col, _id), 0):
            raise _erro_conflito()


class FakeSession:
    def __init__(self, store):
        self.store = store
        self.txn = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def start_transaction(self):
        sessao = self

        class Ctx:
            def __enter__(self_inner):
                sessao.txn = FakeTxn(sessao.store)

            def __exit__(self_inner, tipo, valor, tb):
                txn, sessao.txn = sessao.txn, None
                if tipo is not None:
                    return False                      # abort: descarta a cópia
                if sessao.store.commit_erro is not None:
                    erro, sessao.store.commit_erro = sessao.store.commit_erro, None
                    raise erro
                for col, _id in txn.escritos:         # commit
                    txn.verificar_conflito(col, _id)
                for col, _id in txn.escritos:
                    sessao.store.versoes[(col, _id)] = sessao.store.versoes.get((col, _id), 0) + 1
                sessao.store.data = txn.copia
                sessao.store.commits += 1
                return False

        return Ctx()


class FakeClient:
    def __init__(self, store):
        self.store = store

    def start_session(self):
        return FakeSession(self.store)


class FakeCollection:
    def __init__(self, store, nome):
        self.store, self.nome = store, nome
        self.ganchos = {}      # operação -> callable executado uma vez

    def _docs(self, session):
        base = session.txn.copia if session and session.txn else self.store.data
        return base.setdefault(self.nome, {})

    def _gancho(self, op):
        fn = self.ganchos.pop(op, None)
        if fn:
            fn()

    def find_one(self, filtro, projecao=None, session=None, sort=None):
        achado = next((copy.deepcopy(d) for d in self._docs(session).values() if casa(d, filtro)), None)
        self._gancho("find_one")
        return achado

    def _checar_unicos(self, doc, session):
        for nome, campos, filtro in self.store.unicos.get(self.nome, []):
            if filtro and not casa(doc, filtro):
                continue
            chave = tuple(doc.get(c) for c in campos)
            fontes = [self._docs(session).values(), self.store.data.get(self.nome, {}).values()]
            for fonte in fontes:
                for outro in fonte:
                    if outro["_id"] == doc["_id"] or (filtro and not casa(outro, filtro)):
                        continue
                    if tuple(outro.get(c) for c in campos) == chave:
                        raise DuplicateKeyError(
                            f"E11000 duplicate key error collection: barberdb.{self.nome} index: {nome} "
                            f"dup key: {{ {campos[0]}: {chave[0]!r} }}",
                            11000,
                            {"keyPattern": {c: 1 for c in campos}, "keyValue": dict(zip(campos, chave)),
                             "errmsg": f"index: {nome} dup key"},
                        )

    def insert_one(self, doc, session=None):
        self._gancho("insert_one")
        doc = copy.deepcopy(doc)
        doc.setdefault("_id", ObjectId())
        self._checar_unicos(doc, session)
        self._docs(session)[doc["_id"]] = doc
        if session and session.txn:
            session.txn.escritos.add((self.nome, doc["_id"]))
        return Resultado(inserted_id=doc["_id"])

    def delete_one(self, filtro, session=None):
        self._gancho("delete_one")
        docs = self._docs(session)
        for _id, d in list(docs.items()):
            if casa(d, filtro):
                if session and session.txn:
                    session.txn.verificar_conflito(self.nome, _id)
                    session.txn.escritos.add((self.nome, _id))
                del docs[_id]
                return Resultado(deleted_count=1)
        # documento alterado por transação confirmada após o instantâneo → conflito
        if session and session.txn:
            for _id in docs:
                if (self.nome, _id) in self.store.versoes:
                    session.txn.verificar_conflito(self.nome, _id)
        return Resultado(deleted_count=0)

    def update_many(self, filtro, upd, session=None):
        n = 0
        for _id, d in self._docs(session).items():
            if casa(d, filtro):
                d.update(upd.get("$set", {}))
                if session and session.txn:
                    session.txn.escritos.add((self.nome, _id))
                n += 1
        return Resultado(modified_count=n)

    # --- usados pelo script de índices
    def count_documents(self, filtro):
        return sum(1 for d in self.store.data.get(self.nome, {}).values() if casa(d, filtro))


def commit_externo(store, col, _id, novos_campos):
    """Simula outra transação (ex.: a chamada do barbeiro) confirmada agora."""
    store.data.setdefault(col, {})[_id].update(novos_campos)
    store.versoes[(col, _id)] = store.versoes.get((col, _id), 0) + 1


# ====================================================================== C-01 — desistência
@pytest.fixture
def cenario():
    store = Store()
    cliente_id, barber_id, ag_id = ObjectId(), ObjectId(), ObjectId()
    store.data["agendamentos"] = {ag_id: {
        "_id": ag_id, "cliente_id": cliente_id, "barber_id": barber_id, "servico_id": 1,
        "horario": AGORA + timedelta(hours=1), "status": "agendado",
        "entrada_em": AGORA - timedelta(minutes=30),
    }}
    store.data["barbeiros"] = {barber_id: {"_id": barber_id, "agendamento_ativo_id": None}}
    store.data["desistencias"] = {}
    return {
        "store": store, "client": FakeClient(store), "cliente_id": cliente_id, "barber_id": barber_id,
        "ag_id": ag_id, "ag": store.colecao("agendamentos"), "des": store.colecao("desistencias"),
        "usuario": {"id": str(cliente_id), "email": EMAIL, "role": "cliente"},
    }


def _desistir(c):
    return desistencia.registrar_desistencia(c["client"], c["ag"], c["des"], c["cliente_id"], c["usuario"], AGORA)


def _chamada_confirmada(c):
    commit_externo(c["store"], "agendamentos", c["ag_id"], {"status": "chamado", "chamado_em": AGORA})
    commit_externo(c["store"], "barbeiros", c["barber_id"], {"agendamento_ativo_id": c["ag_id"]})


def _invariante_reserva(store):
    """RN-INT-06: nenhuma reserva aponta para agendamento inexistente."""
    for b in store.data.get("barbeiros", {}).values():
        if b.get("agendamento_ativo_id") is not None:
            assert b["agendamento_ativo_id"] in store.data["agendamentos"]


def test_reproducao_algoritmo_anterior_viola_invariante(cenario):
    """Reprodução do C-01 com o algoritmo anterior (fila_routes.py:30-86 em 2518f51):
    leitura, inserção e remoção por `_id` fora de transação. A chamada confirmada entre a
    leitura e a remoção deixa a reserva apontando para agendamento inexistente."""
    s, ag, des = cenario["store"], cenario["ag"], cenario["des"]
    agendamento = ag.find_one({"cliente_id": cenario["cliente_id"], "status": "agendado"})
    _chamada_confirmada(cenario)
    des.insert_one({"id_agendamento": agendamento["_id"]})
    ag.delete_one({"_id": agendamento["_id"]})
    with pytest.raises(AssertionError):
        _invariante_reserva(s)


def test_desistencia_sucesso_registra_e_remove_atomicamente(cenario):
    ag = _desistir(cenario)
    s = cenario["store"]
    assert ag["_id"] == cenario["ag_id"]
    assert cenario["ag_id"] not in s.data["agendamentos"]
    (reg,) = s.data["desistencias"].values()
    assert reg["id_agendamento"] == cenario["ag_id"] and reg["id_cliente"] == cenario["cliente_id"]
    assert reg["status_anterior"] == "agendado" and reg["motivo"] == "cliente_desistiu_via_site"
    assert reg["tempo_espera_minutos"] == 30
    assert s.commits == 1


def test_sem_agendamento_elegivel_404_sem_registro(cenario):
    cenario["store"].data["agendamentos"].clear()
    with pytest.raises(desistencia.SemAgendamentoElegivel) as e:
        _desistir(cenario)
    assert e.value.status_code == 404
    assert cenario["store"].data["desistencias"] == {} and cenario["store"].commits == 0


def test_cliente_chamado_recebe_404_sem_alteracao(cenario):
    _chamada_confirmada(cenario)
    antes = copy.deepcopy(cenario["store"].data)
    with pytest.raises(desistencia.SemAgendamentoElegivel):
        _desistir(cenario)
    assert cenario["store"].data == antes
    _invariante_reserva(cenario["store"])


def test_chamada_concorrente_vence_desistencia_409_sem_registro(cenario):
    # A chamada confirma entre a leitura e a remoção da desistência (cenário do C-01).
    cenario["ag"].ganchos["find_one"] = lambda: _chamada_confirmada(cenario)
    with pytest.raises(desistencia.ConflitoDesistencia) as e:
        _desistir(cenario)
    s = cenario["store"]
    assert e.value.status_code == 409
    assert s.data["desistencias"] == {}
    assert s.data["agendamentos"][cenario["ag_id"]]["status"] == "chamado"
    _invariante_reserva(s)


def test_corrida_repetida_50_vezes_preserva_invariante():
    for i in range(50):
        store = Store()
        cid, bid, aid = ObjectId(), ObjectId(), ObjectId()
        store.data = {"agendamentos": {aid: {"_id": aid, "cliente_id": cid, "barber_id": bid,
                                             "horario": AGORA, "status": "agendado"}},
                      "barbeiros": {bid: {"_id": bid, "agendamento_ativo_id": None}}, "desistencias": {}}
        ag = store.colecao("agendamentos")
        operacao = ("find_one", "insert_one", "delete_one")[i % 3]
        alvo = ag if operacao != "insert_one" else store.colecao("desistencias")
        alvo.ganchos[operacao] = lambda: (commit_externo(store, "agendamentos", aid, {"status": "chamado"}),
                                          commit_externo(store, "barbeiros", bid, {"agendamento_ativo_id": aid}))
        with pytest.raises(desistencia.ConflitoDesistencia):
            desistencia.registrar_desistencia(FakeClient(store), ag, alvo if operacao == "insert_one"
                                              else store.colecao("desistencias"), cid, {}, AGORA)
        assert store.data["desistencias"] == {}
        _invariante_reserva(store)


def test_remocao_sem_documento_aborta_sem_registro(cenario, monkeypatch):
    monkeypatch.setattr(cenario["ag"], "delete_one", lambda *a, **k: Resultado(deleted_count=0))
    with pytest.raises(desistencia.ConflitoDesistencia):
        _desistir(cenario)
    assert cenario["store"].data["desistencias"] == {}
    assert cenario["ag_id"] in cenario["store"].data["agendamentos"]


def test_falha_na_remocao_desfaz_registro(cenario, monkeypatch):
    def falha(*a, **k):
        raise OperationFailure("falha simulada", code=8000)
    monkeypatch.setattr(cenario["ag"], "delete_one", falha)
    with pytest.raises(desistencia.FalhaDesistencia) as e:
        _desistir(cenario)
    assert e.value.status_code == 500
    assert cenario["store"].data["desistencias"] == {} and cenario["store"].commits == 0


def test_filtro_da_remocao_exige_id_cliente_e_status(cenario, monkeypatch):
    filtros = []
    original = cenario["ag"].delete_one
    monkeypatch.setattr(cenario["ag"], "delete_one",
                        lambda f, session=None: (filtros.append(f), original(f, session=session))[1])
    _desistir(cenario)
    assert filtros == [{"_id": cenario["ag_id"], "cliente_id": cenario["cliente_id"], "status": "agendado"}]


@pytest.mark.parametrize("labels, esperado", [
    (["UnknownTransactionCommitResult"], desistencia.ResultadoDesistenciaIncerto),
    (["TransientTransactionError"], desistencia.ConflitoDesistencia),
    ([], desistencia.ResultadoDesistenciaIncerto),     # erro no commit sem rótulo: não presume rollback
])
def test_erros_no_commit(cenario, labels, esperado):
    cenario["store"].commit_erro = OperationFailure("commit", code=91, details={"errorLabels": labels})
    with pytest.raises(esperado):
        _desistir(cenario)


def test_erro_transitorio_antes_do_commit_e_conflito(cenario, monkeypatch):
    monkeypatch.setattr(cenario["des"], "insert_one", lambda *a, **k: (_ for _ in ()).throw(_erro_conflito()))
    with pytest.raises(desistencia.ConflitoDesistencia):
        _desistir(cenario)
    assert cenario["ag_id"] in cenario["store"].data["agendamentos"]


def test_classificacao_de_erros():
    rotulo = lambda *ls: PyMongoError("x", error_labels=list(ls))  # noqa: E731
    f = desistencia.classificar_erro_transacao
    assert f(rotulo("UnknownTransactionCommitResult"), False) == "incerto"
    assert f(rotulo("TransientTransactionError"), True) == "conflito"
    assert f(rotulo(), True) == "incerto"
    assert f(rotulo(), False) == "falha"


def test_logs_da_desistencia_sem_dados_sensiveis(cenario, monkeypatch, caplog):
    segredo = f"{EMAIL} {cenario['cliente_id']} mongodb+srv://usuario:senha@host"
    monkeypatch.setattr(cenario["ag"], "delete_one",
                        lambda *a, **k: (_ for _ in ()).throw(OperationFailure(segredo, code=8000)))
    with caplog.at_level(logging.DEBUG, logger="app.utils.desistencia"):
        with pytest.raises(desistencia.FalhaDesistencia) as e:
            _desistir(cenario)
    texto = caplog.text + str(e.value) + e.value.detail
    for proibido in (EMAIL, str(cenario["cliente_id"]), "senha@host", "mongodb+srv"):
        assert proibido not in texto
    assert all(r.exc_info is None for r in caplog.records)
    assert e.value.__cause__ is None and e.value.__suppress_context__


# ====================================================================== A-04 — criação
@pytest.fixture
def criar():
    store = Store()
    store.data = {"agendamentos": {}, "nao_comparecimentos": {}}
    store.unicos["agendamentos"] = [
        (criacao.INDICE_CLIENTE_ATIVO, ("cliente_id",), {"status": {"$in": list(criacao.STATUS_ATIVOS)}}),
        (criacao.INDICE_HORARIO_BARBEIRO, ("barber_id", "horario"), {"status": "agendado"}),
    ]
    ag, nc = store.colecao("agendamentos"), store.colecao("nao_comparecimentos")

    def novo(cliente, barbeiro, horario):
        return {"cliente_id": cliente, "barber_id": barbeiro, "horario": horario, "servico_id": 1,
                "preco": 30, "status": "agendado", "created_at": AGORA}

    def executar(doc):
        return criacao.criar_agendamento_transacional(FakeClient(store), ag, nc, doc, AGORA)

    return {"store": store, "ag": ag, "nc": nc, "novo": novo, "executar": executar}


H1, H2 = AGORA + timedelta(hours=1), AGORA + timedelta(hours=2)


def test_criacao_sucesso_e_invalida_notificacoes(criar):
    cliente = ObjectId()
    nid = ObjectId()
    criar["store"].data["nao_comparecimentos"][nid] = {
        "_id": nid, "cliente_id": cliente, "status": "nao_compareceu", "notificacao_visualizada": False,
        "expirado_em": AGORA - timedelta(hours=1)}
    _id = criar["executar"](criar["novo"](cliente, ObjectId(), H1))
    assert _id in criar["store"].data["agendamentos"]
    nc = criar["store"].data["nao_comparecimentos"][nid]
    assert nc["notificacao_invalidada"] is True and nc["notificacao_invalidada_em"] == AGORA


@pytest.mark.parametrize("status", criacao.STATUS_ATIVOS)
def test_cliente_com_agendamento_ativo_recebe_409(criar, status):
    cliente = ObjectId()
    criar["executar"](criar["novo"](cliente, ObjectId(), H1))
    (doc,) = criar["store"].data["agendamentos"].values()
    doc["status"] = status
    with pytest.raises(criacao.ErroCriacaoAgendamento) as e:
        criar["executar"](criar["novo"](cliente, ObjectId(), H2))
    assert (e.value.status_code, e.value.detail) == (409, criacao.MSG_CLIENTE_ATIVO)
    assert len(criar["store"].data["agendamentos"]) == 1


def test_horario_reservado_recebe_409(criar):
    barbeiro = ObjectId()
    criar["executar"](criar["novo"](ObjectId(), barbeiro, H1))
    with pytest.raises(criacao.ErroCriacaoAgendamento) as e:
        criar["executar"](criar["novo"](ObjectId(), barbeiro, H1))
    assert (e.value.status_code, e.value.detail) == (409, criacao.MSG_HORARIO_RESERVADO)


def test_horario_de_agendamento_chamado_continua_livre(criar):
    # RN-AGD-10 preservada (pendente de decisão): só `agendado` ocupa o horário.
    barbeiro = ObjectId()
    criar["executar"](criar["novo"](ObjectId(), barbeiro, H1))
    next(iter(criar["store"].data["agendamentos"].values()))["status"] = "chamado"
    criar["executar"](criar["novo"](ObjectId(), barbeiro, H1))
    assert len(criar["store"].data["agendamentos"]) == 2


def _concorrente(criar, primeiro, segundo):
    """O segundo POST confirma enquanto o primeiro já passou pelas verificações."""
    resultados = []

    def segundo_post():
        try:
            resultados.append(("ok", criar["executar"](segundo)))
        except criacao.ErroCriacaoAgendamento as e:
            resultados.append((e.status_code, e.detail))

    criar["ag"].ganchos["insert_one"] = segundo_post
    try:
        resultados.append(("ok", criar["executar"](primeiro)))
    except criacao.ErroCriacaoAgendamento as e:
        resultados.append((e.status_code, e.detail))
    return resultados


def test_dois_posts_simultaneos_do_mesmo_cliente_um_sucesso(criar):
    cliente = ObjectId()
    r = _concorrente(criar, criar["novo"](cliente, ObjectId(), H1), criar["novo"](cliente, ObjectId(), H2))
    assert sorted(x[0] for x in r if x[0] != "ok") == [409] and sum(x[0] == "ok" for x in r) == 1
    assert (409, criacao.MSG_CLIENTE_ATIVO) in r
    assert len(criar["store"].data["agendamentos"]) == 1


def test_dois_posts_simultaneos_mesmo_horario_um_sucesso(criar):
    barbeiro = ObjectId()
    r = _concorrente(criar, criar["novo"](ObjectId(), barbeiro, H1), criar["novo"](ObjectId(), barbeiro, H1))
    assert sum(x[0] == "ok" for x in r) == 1 and (409, criacao.MSG_HORARIO_RESERVADO) in r
    assert len(criar["store"].data["agendamentos"]) == 1


def _dup(key_pattern=None, errmsg=""):
    detalhes = {"errmsg": errmsg}
    if key_pattern is not None:
        detalhes["keyPattern"] = key_pattern
    return DuplicateKeyError("E11000", 11000, detalhes)


@pytest.mark.parametrize("erro, esperado", [
    (_dup({"cliente_id": 1}), criacao.MSG_CLIENTE_ATIVO),
    (_dup({"barber_id": 1, "horario": 1}), criacao.MSG_HORARIO_RESERVADO),
    (_dup({"_id": 1}), criacao.MSG_DUPLICIDADE_GENERICA),
    (_dup({"email": 1}), criacao.MSG_DUPLICIDADE_GENERICA),
    (_dup(None, f"index: {criacao.INDICE_CLIENTE_ATIVO} dup key"), criacao.MSG_CLIENTE_ATIVO),
    (_dup(None, f"index: {criacao.INDICE_HORARIO_BARBEIRO} dup key"), criacao.MSG_HORARIO_RESERVADO),
    (_dup(None, "index: outro_indice dup key"), criacao.MSG_DUPLICIDADE_GENERICA),
    (_dup(None, ""), criacao.MSG_DUPLICIDADE_GENERICA),
])
def test_diferenciacao_do_409_por_indice(erro, esperado):
    assert criacao.mensagem_duplicidade(erro) == esperado


def test_duplicidade_em_indice_desconhecido_responde_generico_sem_vazar(criar, monkeypatch, caplog):
    erro = _dup({"_id": 1}, f"E11000 dup key: {{ email: \"{EMAIL}\" }}")
    monkeypatch.setattr(criar["ag"], "insert_one", lambda *a, **k: (_ for _ in ()).throw(erro))
    with caplog.at_level(logging.DEBUG, logger="app.utils.agendamento_criacao"):
        with pytest.raises(criacao.ErroCriacaoAgendamento) as e:
            criar["executar"](criar["novo"](ObjectId(), ObjectId(), H1))
    assert (e.value.status_code, e.value.detail) == (409, criacao.MSG_DUPLICIDADE_GENERICA)
    assert EMAIL not in caplog.text + e.value.detail
    assert all(r.exc_info is None for r in caplog.records)


@pytest.mark.parametrize("labels, fase_commit, esperado", [
    (["TransientTransactionError"], False, (409, criacao.MSG_CONFLITO)),
    (["UnknownTransactionCommitResult"], True, (500, criacao.MSG_RESULTADO_INCERTO)),
    ([], True, (500, criacao.MSG_RESULTADO_INCERTO)),
    ([], False, (500, criacao.MSG_FALHA)),
])
def test_conflitos_transacionais_sem_detalhes_internos(criar, monkeypatch, labels, fase_commit, esperado, caplog):
    erro = OperationFailure(f"detalhe interno {EMAIL}", code=112, details={"errorLabels": labels})
    if fase_commit:
        criar["store"].commit_erro = erro
    else:
        monkeypatch.setattr(criar["nc"], "update_many", lambda *a, **k: (_ for _ in ()).throw(erro))
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(criacao.ErroCriacaoAgendamento) as e:
            criar["executar"](criar["novo"](ObjectId(), ObjectId(), H1))
    assert (e.value.status_code, e.value.detail) == esperado
    assert EMAIL not in caplog.text and "detalhe interno" not in e.value.detail
    if not fase_commit:
        assert criar["store"].data["agendamentos"] == {}       # abortada: nada gravado


# ====================================================================== rotas (análise estática)
def _funcao(caminho, nome):
    arvore = ast.parse(caminho.read_text(encoding="utf-8"))
    return next(n for n in ast.walk(arvore) if isinstance(n, ast.AsyncFunctionDef) and n.name == nome)


def _chamadas(no, prefixo):
    return [n for n in ast.walk(no) if isinstance(n, ast.Call) and ast.unparse(n.func).startswith(prefixo)]


def _rota_notifica_somente_apos_transacao(fn, funcao_transacional, erro):
    corpo = fn.body
    idx = next(i for i, st in enumerate(corpo) if isinstance(st, ast.Try)
               and _chamadas(st, funcao_transacional))
    bloco = corpo[idx]
    assert [ast.unparse(h.type) for h in bloco.handlers] == [erro]
    assert all(isinstance(h.body[-1], ast.Raise) for h in bloco.handlers)       # falha nunca prossegue
    assert not _chamadas(bloco, "manager.") and not _chamadas(bloco, "notificar_")
    antes = ast.Module(body=corpo[:idx], type_ignores=[])
    assert not _chamadas(antes, "manager.") and not _chamadas(antes, "notificar_")
    depois = ast.Module(body=corpo[idx + 1:], type_ignores=[])
    assert _chamadas(depois, "manager.")
    return antes, depois


def test_rota_sair_fila_transacional_e_eventos_apos_commit():
    fn = _funcao(APP / "routes" / "fila_routes.py", "sair_fila")
    antes, depois = _rota_notifica_somente_apos_transacao(fn, "registrar_desistencia", "ErroDesistencia")
    for no in (antes, depois):
        assert not _chamadas(no, "desistencias_collection.") and not _chamadas(no, "agendamentos_collection.")
    assert "print(" not in ast.unparse(fn)


def test_rota_criar_agendamento_verifica_dentro_da_transacao():
    fn = _funcao(APP / "routes" / "agendamento_routes.py", "criar_agendamento")
    antes, depois = _rota_notifica_somente_apos_transacao(
        fn, "criar_agendamento_transacional", "ErroCriacaoAgendamento")
    assert not _chamadas(antes, "agendamentos_collection.")      # nenhuma verificação fora da transação
    assert not _chamadas(depois, "agendamentos_collection.")
    assert "logger.exception" not in ast.unparse(fn)


# ====================================================================== A-03 — script de índices
def test_importacao_do_script_nao_conecta():
    sys.modules.pop("scripts.indices_integridade", None)
    mod = importlib.import_module("scripts.indices_integridade")      # MongoClient bloqueado pelo conftest
    assert not hasattr(mod, "MongoClient") and not hasattr(mod, "db") and not hasattr(mod, "client")
    assert "load_dotenv" not in (BACKEND / "scripts" / "indices_integridade.py").read_text(encoding="utf-8")


idx = importlib.import_module("scripts.indices_integridade")


def test_especificacao_dos_indices_autorizados():
    especs = {e.nome: e for e in idx.INDICES}
    assert set(especs) == {criacao.INDICE_CLIENTE_ATIVO, criacao.INDICE_HORARIO_BARBEIRO,
                           idx.INDICE_NAO_COMPARECIMENTO, idx.INDICE_EMAIL}
    c = especs[criacao.INDICE_CLIENTE_ATIVO]
    assert (c.colecao, c.chaves) == ("agendamentos", (("cliente_id", 1),))
    assert c.opcoes() == {"name": c.nome, "unique": True,
                          "partialFilterExpression": {"status": {"$in": ["agendado", "chamado", "em_atendimento"]}}}
    h = especs[criacao.INDICE_HORARIO_BARBEIRO]
    assert h.chaves == (("barber_id", 1), ("horario", 1))
    assert h.opcoes()["partialFilterExpression"] == {"status": "agendado"}
    n = especs[idx.INDICE_NAO_COMPARECIMENTO]
    assert (n.colecao, n.chaves) == ("nao_comparecimentos", (("agendamento_id", 1),))
    assert n.opcoes() == {"name": n.nome, "unique": True}
    assert all(e.colecao != "desistencias" for e in idx.INDICES)      # pendente (RM-F0-02)


class FakeIdxColl(FakeCollection):
    def __init__(self, db, nome):
        super().__init__(db.store, nome)
        self.db = db

    def index_information(self):
        return copy.deepcopy(self.db.indices.setdefault(self.nome, {"_id_": {"key": [("_id", 1)], "v": 2}}))

    def create_index(self, chaves, name, unique=False, partialFilterExpression=None):
        self.db.criacoes.append(name)
        if name in self.db.falhar:
            raise OperationFailure(f"E11000 dup key {{ cliente_id: \"{EMAIL}\" }}", code=11000)
        info = {"key": list(chaves), "unique": unique, "v": 2}
        if partialFilterExpression is not None:
            info["partialFilterExpression"] = partialFilterExpression
        self.db.indices.setdefault(self.nome, {"_id_": {"key": [("_id", 1)], "v": 2}})[name] = info
        return name

    def find(self, filtro, projecao=None):
        # Suporta apenas o filtro usado por problemas_emails ({campo: {"$type": "string"}}).
        (campo, cond), = filtro.items()
        assert cond == {"$type": "string"}
        docs = [d for d in self.store.data.get(self.nome, {}).values() if isinstance(d.get(campo), str)]
        return iter([{campo: d[campo]} for d in docs])

    def aggregate(self, pipeline):
        docs = [d for d in self.store.data.get(self.nome, {}).values() if casa(d, pipeline[0]["$match"])]
        campos = [v[1:] for v in pipeline[1]["$group"]["_id"].values()]
        grupos = {}
        for d in docs:
            chave = tuple(repr(d.get(c)) for c in campos)
            grupos[chave] = grupos.get(chave, 0) + 1
        dup = [n for n in grupos.values() if n > 1]
        return iter([{"_id": None, "grupos": len(dup), "documentos": sum(dup)}] if dup else [])


class FakeDB:
    def __init__(self, versao="8.0.13"):
        self.store = Store()
        self.versao = versao
        self.indices = {}
        self.criacoes = []
        self.falhar = set()
        self.comandos = []

    def command(self, nome):
        self.comandos.append(nome)
        assert nome == "buildInfo"
        return {"version": self.versao}

    def __getitem__(self, nome):
        return FakeIdxColl(self, nome)

    def inserir(self, col, **doc):
        doc.setdefault("_id", ObjectId())
        self.store.data.setdefault(col, {})[doc["_id"]] = doc


def _db_valido():
    db = FakeDB()
    db.inserir("agendamentos", cliente_id=ObjectId(), barber_id=ObjectId(), horario=H1, status="agendado")
    db.inserir("agendamentos", cliente_id=ObjectId(), barber_id=ObjectId(), horario=H1, status="chamado")
    db.inserir("nao_comparecimentos", agendamento_id=ObjectId(), cliente_id=ObjectId())
    return db


def test_verificacao_aprovada_nao_cria_nada():
    db = _db_valido()
    rel = idx.verificar(db)
    assert rel["problemas"] == [] and db.criacoes == [] and idx.codigo_saida(rel) == 0
    assert [i["situacao"] for i in rel["indices"]] == ["ausente"] * len(idx.INDICES)


def test_aplicar_cria_e_e_idempotente():
    db = _db_valido()
    r1 = idx.aplicar(db)
    assert r1["resultado"] == "sucesso" and r1["criados"] == [e.nome for e in idx.INDICES]
    antes = copy.deepcopy(db.store.data)
    r2 = idx.aplicar(db)
    assert r2["resultado"] == "sucesso" and r2["criados"] == [] and len(r2["ja_existentes"]) == len(idx.INDICES)
    assert db.criacoes == [e.nome for e in idx.INDICES]                     # nenhuma recriação
    assert db.store.data == antes                                           # documentos intocados
    assert idx.codigo_saida(r2) == 0


def test_indice_equivalente_com_outro_nome_e_aceito_e_filtro_eq_normalizado():
    db = _db_valido()
    db.indices["agendamentos"] = {
        "_id_": {"key": [("_id", 1)]},
        "manual_horario": {"key": [("barber_id", 1), ("horario", 1)], "unique": True,
                           "partialFilterExpression": {"status": {"$eq": "agendado"}}},
    }
    rel = idx.aplicar(db)
    assert rel["resultado"] == "sucesso"
    assert criacao.INDICE_HORARIO_BARBEIRO not in db.criacoes


@pytest.mark.parametrize("existente", [
    {"key": [("barber_id", 1), ("horario", 1)], "unique": False},                        # não único
    {"key": [("barber_id", 1), ("horario", 1)], "unique": True},                         # sem filtro parcial
    {"key": [("barber_id", 1), ("horario", 1)], "unique": True,
     "partialFilterExpression": {"status": {"$in": ["agendado", "chamado"]}}},           # filtro diferente
])
def test_indice_existente_com_opcoes_diferentes_aborta_sem_remover(existente):
    db = _db_valido()
    db.indices["agendamentos"] = {"_id_": {"key": [("_id", 1)]}, "manual": existente}
    rel = idx.aplicar(db)
    assert rel["resultado"] == "abortado" and db.criacoes == []
    assert any(p["codigo"] == "conflito_indice" for p in rel["problemas"])
    assert "manual" in db.indices["agendamentos"]                          # nada removido
    assert idx.codigo_saida(rel) == 1


@pytest.mark.parametrize("extra", [
    {"collation": {"locale": "pt", "strength": 1}}, {"sparse": True}, {"hidden": True},
    {"expireAfterSeconds": 60}, {"prepareUnique": True},
])
@pytest.mark.parametrize("nome", ["manual", criacao.INDICE_HORARIO_BARBEIRO])
def test_opcoes_adicionais_impedem_equivalencia(extra, nome):
    db = _db_valido()
    db.indices["agendamentos"] = {"_id_": {"key": [("_id", 1)], "v": 2}, nome: {
        "key": [("barber_id", 1), ("horario", 1)], "unique": True, "v": 2,
        "partialFilterExpression": {"status": "agendado"}, **extra}}
    rel = idx.aplicar(db)
    assert rel["resultado"] == "abortado" and db.criacoes == []
    (p,) = [p for p in rel["problemas"] if p["codigo"] == "conflito_indice"]
    assert next(iter(extra)) in p["detalhe"]


def test_mesmo_nome_com_opcoes_diferentes_aborta():
    db = _db_valido()
    db.indices["nao_comparecimentos"] = {idx.INDICE_NAO_COMPARECIMENTO: {"key": [("agendamento_id", 1)]}}
    rel = idx.aplicar(db)
    assert rel["resultado"] == "abortado" and db.criacoes == []


def test_versao_incompativel_aborta_antes_de_ler_dados():
    db = _db_valido()
    db.versao = "5.0.24"
    rel = idx.aplicar(db)
    assert rel["resultado"] == "abortado" and rel["problemas"][0]["codigo"] == "versao_incompativel"
    assert db.criacoes == []


@pytest.mark.parametrize("preparar, codigo", [
    (lambda db, c: [db.inserir("agendamentos", cliente_id=c, barber_id=ObjectId(), horario=H2,
                               status="agendado") for _ in range(2)], "duplicidade"),
    (lambda db, c: [db.inserir("agendamentos", cliente_id=ObjectId(), barber_id=c, horario=H2,
                               status="agendado") for _ in range(2)], "duplicidade"),
    (lambda db, c: [db.inserir("nao_comparecimentos", agendamento_id=c) for _ in range(2)], "duplicidade"),
    (lambda db, c: db.inserir("agendamentos", barber_id=c, horario=H2, status="chamado"), "campo_ausente"),
    (lambda db, c: db.inserir("nao_comparecimentos", agendamento_id=None), "valor_nulo"),
    (lambda db, c: db.inserir("agendamentos", cliente_id=str(c), barber_id=c, horario=H2,
                              status="agendado"), "tipo_inesperado"),
    (lambda db, c: db.inserir("agendamentos", cliente_id=c, barber_id=c, horario=H2, status="na_fila"),
     "estado_legado"),
    (lambda db, c: db.inserir("agendamentos", cliente_id=c, barber_id=c, horario=H2, status="pausado"),
     "estado_desconhecido"),
])
def test_incompatibilidades_abortam_sem_alterar_documentos(preparar, codigo):
    db = _db_valido()
    preparar(db, ObjectId())
    antes = copy.deepcopy(db.store.data)
    rel = idx.aplicar(db)
    assert rel["resultado"] == "abortado" and db.criacoes == []
    assert codigo in {p["codigo"] for p in rel["problemas"]}
    assert db.store.data == antes


def test_documentos_fora_do_escopo_parcial_nao_contam_como_duplicidade():
    db = _db_valido()
    b = ObjectId()
    db.inserir("agendamentos", cliente_id=ObjectId(), barber_id=b, horario=H2, status="agendado")
    db.inserir("agendamentos", cliente_id=ObjectId(), barber_id=b, horario=H2, status="em_atendimento")
    assert idx.verificar(db)["problemas"] == []


def test_falha_parcial_de_criacao_nao_declara_sucesso():
    db = _db_valido()
    db.falhar = {criacao.INDICE_HORARIO_BARBEIRO}
    rel = idx.aplicar(db)
    assert rel["resultado"] == "parcial" and idx.codigo_saida(rel) == 2
    assert rel["criados"] == [criacao.INDICE_CLIENTE_ATIVO]
    assert rel["falha"] == {"indice": criacao.INDICE_HORARIO_BARBEIRO, "erro": "OperationFailure", "codigo": 11000}
    assert rel["nao_tentados"] == [idx.INDICE_NAO_COMPARECIMENTO, idx.INDICE_EMAIL]
    assert EMAIL not in json.dumps(rel, default=str)


def test_falha_na_primeira_criacao_e_falha_total():
    db = _db_valido()
    db.falhar = {criacao.INDICE_CLIENTE_ATIVO}
    rel = idx.aplicar(db)
    assert rel["resultado"] == "falha" and rel["criados"] == [] and idx.codigo_saida(rel) == 2


def test_relatorio_sem_valores_de_documentos():
    db = _db_valido()
    c = ObjectId()
    for _ in range(2):
        db.inserir("agendamentos", cliente_id=c, barber_id=ObjectId(), horario=H2, status="agendado",
                   email=EMAIL)
    texto = json.dumps(idx.aplicar(db), default=str)
    assert str(c) not in texto and EMAIL not in texto


def test_main_sem_url_nao_conecta():
    saida = io.StringIO()
    with redirect_stdout(saida):
        assert idx.main(["--banco", "teste_ficticio"], environ={}) == 3
    assert "MONGO_URL" in saida.getvalue()


def test_main_exige_banco_explicito():
    with pytest.raises(SystemExit):
        idx.main([], environ={"MONGO_URL": "mongodb://127.0.0.1:1"})


def test_main_nao_expoe_url_em_falha_de_conexao():
    url = "mongodb://usuario:senha-ficticia@host-ficticio:27017"
    saida = io.StringIO()
    with redirect_stdout(saida):                       # MongoClient bloqueado pela trava → erro tratado
        assert idx.main(["--banco", "teste_ficticio"], environ={"MONGO_URL": url}) == 3
    assert "senha-ficticia" not in saida.getvalue() and "host-ficticio" not in saida.getvalue()


# ====================================================================== frontend (análise estática)
def _handle_agendar():
    fonte = (FRONT / "app" / "agenda" / "page.jsx").read_text(encoding="utf-8")
    inicio = fonte.index("const handleAgendar = async")
    fim = fonte.index("// RENDERIZAÇÃO", inicio)
    return fonte, fonte[inicio:fim]


def test_frontend_trava_sincrona_antes_de_qualquer_efeito():
    fonte, corpo = _handle_agendar()
    assert "const envioEmAndamentoRef = useRef(false);" in fonte
    assert "const [enviando, setEnviando] = useState(false);" in fonte
    retorno = corpo.index("if (envioEmAndamentoRef.current)")
    assert retorno < corpo.index("setMsgErro(") and retorno < corpo.index("fetch(")
    trava = corpo.index("envioEmAndamentoRef.current = true;")
    assert trava < corpo.index("setEnviando(true);") < corpo.index("try {") < corpo.index("fetch(")
    # validações continuam antes da trava (mensagens preservadas)
    assert corpo.index('"Escolha uma data, horário, serviço e barbeiro!"') < trava
    assert corpo.index('"Aguarde a consulta e escolha um horário disponível."') < trava


def test_frontend_libera_trava_em_finally():
    _, corpo = _handle_agendar()
    final = corpo[corpo.index("} finally {"):]
    assert "envioEmAndamentoRef.current = false;" in final and "setEnviando(false);" in final
    assert corpo.count("fetch(") == 1
    for msg in ('"Erro ao realizar agendamento"', '"Erro ao conectar com o servidor"',
                '"Agendamento realizado com sucesso!"', 'router.push("/fila")'):
        assert msg in corpo


def test_frontend_botao_desabilitado_durante_envio():
    fonte, _ = _handle_agendar()
    assert fonte.count("enviando={enviando}") == 2                # page → AgendaContent → AgendaForm
    form = (FRONT / "components" / "Agenda" / "AgendaForms.jsx").read_text(encoding="utf-8")
    botao = re.search(r'<button\s+type="submit"(.*?)</button>', form, re.S).group(1)
    assert "disabled={enviando}" in botao
    assert "enviando = false," in form
