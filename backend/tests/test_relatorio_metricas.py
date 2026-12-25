"""RF01.2: relatório de atendimentos (FAL-0009, FAL-0010 e proteções de FAL-0008/FAL-0011).

Executa a função real da rota, extraída de admin_routes.py, sobre coleções em memória.
O pipeline é interpretado por um simulador restrito aos operadores usados na rota, que
recusa qualquer outro. É simulação: não substitui a validação em MongoDB real.
O $group simulado devolve os grupos na ordem de chegada; o MongoDB não garante ordem
alguma, por isso a ordenação também é verificada diretamente no pipeline.
"""

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from bson import ObjectId
from fastapi import Depends, HTTPException

ROTA = Path(__file__).resolve().parents[1] / "app" / "routes" / "admin_routes.py"
SP = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 16, 15, 0, tzinfo=SP)  # quarta-feira
USUARIO_A, USUARIO_B = ObjectId(), ObjectId()
BARBEIRO_A, BARBEIRO_B = ObjectId(), ObjectId()
ADMIN = {"id": str(ObjectId()), "role": "admin"}
A = {"id": str(USUARIO_A), "role": "barbeiro"}
B = {"id": str(USUARIO_B), "role": "barbeiro"}
CATALOGO = [
    {"_id": 1, "nome": "Corte de cabelo", "preco": 30, "status": "ativo"},
    {"_id": 2, "nome": "Barba", "preco": 15, "status": "ativo"},
    {"_id": 3, "nome": "Corte e barba", "preco": 45, "status": "ativo"},
]
PRECOS = {s["_id"]: s["preco"] for s in CATALOGO}
CAMPOS_RESPOSTA = {"faturamentoHoje", "faturamentoSemana", "faturamentoMes", "faturamentoTotal", "relatorio"}
CAMPOS_DIA = {"data", "servicos", "total_finalizados", "total_cancelados", "faturamento"}
CAMPOS_SERVICO = {"servico_id", "status", "total", "valor_total"}


# ---------------------------------------------------------------- simulador
AUSENTE = object()


def _ler(doc, caminho):
    for parte in caminho.split("."):
        if not isinstance(doc, dict) or parte not in doc:
            return AUSENTE
        doc = doc[parte]
    return doc


def _nulo(valor):
    return None if valor is AUSENTE else valor


def _truncar(data, unidade, fuso):
    d = data.astimezone(ZoneInfo(fuso)).replace(hour=0, minute=0, second=0, microsecond=0)
    return {"day": d, "week": d - timedelta(days=d.weekday()), "month": d.replace(day=1)}[unidade]


def _somar(data, unidade, n):
    if unidade == "week":
        return data + timedelta(weeks=n)
    assert unidade == "month" and data.day == 1
    total = data.year * 12 + data.month - 1 + n
    return data.replace(year=total // 12, month=total % 12 + 1)


def _avaliar(expr, doc):
    if isinstance(expr, str) and expr == "$$NOW":
        return AGORA
    if isinstance(expr, str) and expr.startswith("$"):
        return _ler(doc, expr[1:])
    if not isinstance(expr, dict):
        return expr
    if not any(k.startswith("$") for k in expr):
        campos = {k: _avaliar(v, doc) for k, v in expr.items()}
        return {k: v for k, v in campos.items() if v is not AUSENTE}
    (op, arg), = expr.items()
    if op == "$cond":
        return _avaliar(arg[1] if _avaliar(arg[0], doc) else arg[2], doc)
    if op == "$and":
        return all(_avaliar(a, doc) for a in arg)
    if op in ("$eq", "$gte", "$lt"):
        x, y = (_nulo(_avaliar(a, doc)) for a in arg)
        if op == "$eq":
            return x == y
        if x is None or y is None:  # null é menor que qualquer data
            return (y is None) if op == "$gte" else (x is None and y is not None)
        return x >= y if op == "$gte" else x < y
    if op == "$ifNull":
        x = _nulo(_avaliar(arg[0], doc))
        return _avaliar(arg[1], doc) if x is None else x
    if op == "$dateToString":
        x = _nulo(_avaliar(arg["date"], doc))
        return None if x is None else x.astimezone(ZoneInfo(arg["timezone"])).strftime(arg["format"])
    if op == "$dateFromString":
        x = _nulo(_avaliar(arg["dateString"], doc))
        return None if x is None else datetime.strptime(x, arg["format"]).replace(tzinfo=ZoneInfo(arg["timezone"]))
    if op == "$dateTrunc":
        assert arg.get("startOfWeek", "monday") == "monday"
        return _truncar(_avaliar(arg["date"], doc), arg["unit"], arg["timezone"])
    if op == "$dateAdd":
        return _somar(_avaliar(arg["startDate"], doc), arg["unit"], arg["amount"])
    raise AssertionError(f"operador fora do simulador: {op}")


def _casa(doc, filtro):
    for campo, cond in filtro.items():
        valor = _nulo(_ler(doc, campo))
        if not isinstance(cond, dict):
            if valor != cond:
                return False
            continue
        for op, limite in cond.items():
            if op == "$in":
                ok = valor in limite
            elif op in ("$gte", "$lt"):
                ok = valor is not None and (valor >= limite if op == "$gte" else valor < limite)
            else:
                raise AssertionError(f"filtro fora do simulador: {op}")
            if not ok:
                return False
    return True


def _chave(valor):
    return repr(sorted(valor.items(), key=str)) if isinstance(valor, dict) else repr(valor)


def _agrupar(docs, spec):
    grupos = {}
    for doc in docs:
        ident = _nulo(_avaliar(spec["_id"], doc))
        grupo = grupos.setdefault(_chave(ident), {"_id": ident})
        for campo, acumulador in spec.items():
            if campo == "_id":
                continue
            (op, expr), = acumulador.items()
            valor = _avaliar(expr, doc)
            if op == "$sum":
                soma = valor if isinstance(valor, (int, float)) else 0
                grupo[campo] = grupo.get(campo, 0) + soma
            elif op == "$push":
                grupo.setdefault(campo, [])
                if valor is not AUSENTE:
                    grupo[campo].append(valor)
            else:
                raise AssertionError(f"acumulador fora do simulador: {op}")
    return list(grupos.values())


class Colecao:
    def __init__(self, base, docs):
        self.base, self.docs, self.pipelines, self.buscas = base, docs, [], []

    def find_one(self, filtro):
        return next((d for d in self.docs if _casa(d, filtro)), None)

    def find(self, filtro, projecao=None):
        self.buscas.append(filtro)
        return [{k: v for k, v in d.items() if not projecao or k == "_id" or projecao.get(k)}
                for d in self.docs if _casa(d, filtro)]

    def aggregate(self, pipeline):
        self.pipelines.append(pipeline)
        return self._rodar(self.docs, pipeline)

    def _rodar(self, docs, pipeline):
        docs = [dict(d) for d in docs]
        for etapa in pipeline:
            (op, spec), = etapa.items()
            if op == "$match":
                docs = [d for d in docs if _casa(d, spec)]
            elif op == "$set":
                docs = [{**d, **{k: v for k, e in spec.items() if (v := _avaliar(e, d)) is not AUSENTE}} for d in docs]
            elif op == "$unionWith":
                docs += self._rodar(self.base[spec["coll"]].docs, spec["pipeline"])
            elif op == "$project":
                docs = [self._projetar(d, spec) for d in docs]
            elif op == "$group":
                docs = _agrupar(docs, spec)
            elif op == "$sort":
                for campo, sentido in reversed(list(spec.items())):
                    docs.sort(key=lambda d: ((v := _nulo(_ler(d, campo))) is not None, v or 0), reverse=sentido < 0)
            else:
                raise AssertionError(f"etapa fora do simulador: {op}")
        return docs

    @staticmethod
    def _projetar(doc, spec):
        saida = {} if spec.get("_id") == 0 or "_id" not in doc else {"_id": doc["_id"]}
        for campo, expr in spec.items():
            if campo != "_id":
                valor = _ler(doc, campo) if expr == 1 else _avaliar(expr, doc)
                if valor is not AUSENTE:
                    saida[campo] = valor
        return saida


# ---------------------------------------------------------------- fixtures
def dia(texto, hora=12):
    return datetime.fromisoformat(texto).replace(hour=hora, tzinfo=SP).astimezone(timezone.utc)


def feito(data, servico_id, barbeiro=BARBEIRO_A, **extra):
    doc = {"_id": ObjectId(), "barber_id": barbeiro, "servico_id": servico_id,
           "preco": PRECOS.get(servico_id, 50), "status": "finalizado", "finalizado_em": dia(data)}
    doc.update(extra)
    return {k: v for k, v in doc.items() if v is not AUSENTE}


def cancelado(data, servico_id, barbeiro=BARBEIRO_A):
    return {"_id": ObjectId(), "barber_id": barbeiro, "servico_id": servico_id,
            "data_agendamento": dia(data), "data_desistencia": dia(data, 10)}


def montar(atendidos=(), desistencias=(), catalogo=CATALOGO):
    base = {}
    base["atendidos"] = Colecao(base, list(atendidos))
    base["desistencias"] = Colecao(base, list(desistencias))
    base["servicos"] = Colecao(base, list(catalogo))
    base["barbeiros"] = Colecao(base, [
        {"_id": BARBEIRO_A, "usuario_id": USUARIO_A, "ativo": True},
        {"_id": BARBEIRO_B, "usuario_id": USUARIO_B, "ativo": True},
    ])
    return base


def consultar(base, usuario=ADMIN, **periodo):
    arvore = ast.parse(ROTA.read_text(encoding="utf-8"))
    funcao = next(n for n in arvore.body if getattr(n, "name", "") == "get_relatorio_atendimentos")
    funcao.decorator_list = []
    g = {"datetime": datetime, "timedelta": timedelta, "timezone": timezone, "ObjectId": ObjectId,
         "HTTPException": HTTPException, "Depends": Depends, "get_current_user": None,
         **{f"{nome}_collection": colecao for nome, colecao in base.items()}}
    exec(compile(ast.Module(body=[funcao], type_ignores=[]), str(ROTA), "exec"), g)
    corrotina = g["get_relatorio_atendimentos"](usuario=usuario, **periodo)
    try:
        corrotina.send(None)
    except StopIteration as fim:
        return fim.value
    raise AssertionError("a rota não deveria aguardar nada")


def datas(resposta):
    return [d["data"] for d in resposta["relatorio"]]


def nomes(resposta):
    return {s.get("servico_id"): s.get("nome", "CAMPO AUSENTE") for d in resposta["relatorio"] for s in d["servicos"]}


COMBINADOS = dict(
    atendidos=[feito("2026-12-14", 1), *[feito("2026-12-14", 2) for _ in range(3)]],
    desistencias=[cancelado("2026-12-14", 1) for _ in range(4)],
)
DOIS_BARBEIROS = dict(
    atendidos=[feito("2026-12-14", 1), feito("2026-12-15", 2), feito("2026-12-14", 3, BARBEIRO_B)],
    desistencias=[cancelado("2026-12-14", 1), cancelado("2026-12-15", 1, BARBEIRO_B), cancelado("2026-12-15", 2, BARBEIRO_B)],
)


# ---------------------------------------------------------------- casos
def test_mt01_sem_registros():
    assert consultar(montar()) == {"faturamentoHoje": 0, "faturamentoSemana": 0, "faturamentoMes": 0,
                                   "faturamentoTotal": 0, "relatorio": []}


def test_mt08_servico_novo_tem_nome():
    base = montar([feito("2026-12-14", 6)], catalogo=[*CATALOGO, {"_id": 6, "nome": "Platinado", "status": "ativo"}])
    assert nomes(consultar(base)) == {6: "Platinado"}


def test_mt09_servico_inativo_mantem_nome():
    catalogo = [{**s, "status": "inativo"} if s["_id"] == 2 else s for s in CATALOGO]
    assert nomes(consultar(montar([feito("2026-12-14", 2)], catalogo=catalogo))) == {2: "Barba"}


def test_mt10_sem_identificacao_suficiente_fica_explicito_e_nao_some():
    base = montar([feito("2026-12-14", 99), feito("2026-12-14", AUSENTE), feito("2026-12-14", 1)])
    resposta = consultar(base)
    assert nomes(resposta) == {99: None, None: None, 1: "Corte de cabelo"}
    assert resposta["relatorio"][0]["total_finalizados"] == 3


def test_mt11_dias_em_ordem_cronologica():
    base = montar([feito(d, 1) for d in ("2026-12-15", "2026-12-12", "2026-12-14")], [cancelado("2026-12-13", 1)])
    assert datas(consultar(base)) == ["2026-12-12", "2026-12-13", "2026-12-14", "2026-12-15"]


def test_mt11_consulta_ordena_por_data_antes_de_montar_a_lista():
    base = montar([feito("2026-12-14", 1)])
    consultar(base)
    pipeline = base["atendidos"].pipelines[0]
    final = max(i for i, etapa in enumerate(pipeline) if "$group" in etapa)
    assert "relatorio" in pipeline[final]["$group"]
    assert pipeline[final - 1] == {"$sort": {"data_datetime": 1}}


def test_mt12_virada_de_mes():
    base = montar([feito(d, 1) for d in ("2026-12-02", "2026-11-30", "2026-12-01")])
    assert datas(consultar(base)) == ["2026-11-30", "2026-12-01", "2026-12-02"]


def test_mt13_virada_de_ano():
    base = montar([feito(d, 1) for d in ("2026-01-01", "2025-12-31")])
    assert datas(consultar(base)) == ["2025-12-31", "2026-01-01"]


def test_mt14_filtro_por_periodo_em_ordem():
    base = montar([feito(d, 1) for d in ("2026-12-13", "2026-12-10", "2026-12-12", "2026-12-14", "2026-12-11")])
    resposta = consultar(base, data_inicio="2026-12-11", data_fim="2026-12-13")
    assert datas(resposta) == ["2026-12-11", "2026-12-12", "2026-12-13"]


def test_mt19_faturamento_so_de_finalizados_e_preco_historico():
    catalogo = [{**s, "preco": 999} for s in CATALOGO]  # preço atual não recalcula o histórico
    resposta = consultar(montar(**COMBINADOS, catalogo=catalogo))
    assert resposta["faturamentoTotal"] == 75
    assert resposta["faturamentoSemana"] == 75 and resposta["faturamentoMes"] == 75
    assert resposta["faturamentoHoje"] == 0
    assert all(s["valor_total"] == 0 for s in resposta["relatorio"][0]["servicos"] if s["status"] == "cancelado")


def test_mt20_isolamento_entre_barbeiros():
    def totais(usuario):
        r = consultar(montar(**DOIS_BARBEIROS), usuario)
        return (sum(d["total_finalizados"] for d in r["relatorio"]),
                sum(d["total_cancelados"] for d in r["relatorio"]), r["faturamentoTotal"])

    assert totais(A) == (2, 1, 45)
    assert totais(B) == (1, 2, 45)
    assert totais(ADMIN) == (3, 3, 90)


def test_mt21_totais_batem_com_os_documentos():
    base = montar(**DOIS_BARBEIROS)
    relatorio = consultar(base)["relatorio"]
    for status, campo, colecao in (("finalizado", "total_finalizados", "atendidos"),
                                   ("cancelado", "total_cancelados", "desistencias")):
        por_servico = sum(s["total"] for d in relatorio for s in d["servicos"] if s["status"] == status)
        assert por_servico == sum(d[campo] for d in relatorio) == len(base[colecao].docs)


def test_mt22_contrato_preserva_campos_e_so_acrescenta_nome():
    resposta = consultar(montar(**COMBINADOS))
    assert set(resposta) == CAMPOS_RESPOSTA
    for d in resposta["relatorio"]:
        assert set(d) == CAMPOS_DIA
        for s in d["servicos"]:
            assert set(s) - {"nome"} == CAMPOS_SERVICO


@pytest.mark.parametrize("usuario, codigo", [({"id": str(ObjectId()), "role": "cliente"}, 403),
                                             ({"id": str(ObjectId()), "role": "barbeiro"}, 404)])
def test_mt20_perfil_sem_acesso(usuario, codigo):
    with pytest.raises(HTTPException) as erro:
        consultar(montar(**DOIS_BARBEIROS), usuario)
    assert erro.value.status_code == codigo
