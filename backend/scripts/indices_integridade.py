"""Índices únicos de integridade (A-03, RM-F4-01; base de A-04 e RM-F4-06).

Script versionado, declarativo e idempotente, independente do lifespan da aplicação.
Não conecta ao banco durante a importação: a conexão só é criada em `main()`.

Uso (diretório `backend`), somente com autorização e contra banco explicitamente escolhido:

    MONGO_URL=<url> python -m scripts.indices_integridade --banco <nome>            # verificação
    MONGO_URL=<url> python -m scripts.indices_integridade --banco <nome> --aplicar  # criação

O script não lê arquivos .env, não exibe a URL, não exclui, não modifica nem consolida
documentos e não remove índices. Antes de criar, verifica:
- versão do MongoDB (filtro parcial com `$in` exige 6.0 ou superior);
- índices existentes e suas opções (mesmo nome ou mesmas chaves com opções diferentes; opções
  adicionais como collation, sparse, hidden ou expireAfterSeconds impedem a equivalência);
- duplicidades, campos ausentes, valores nulos e tipos inesperados no escopo de cada índice;
- estados legados (`na_fila`, `aguardando`) e desconhecidos em `agendamentos`.
Qualquer problema aborta a criação. O relatório contém apenas contagens, nomes de índices,
campos e estados; nunca valores de documentos.

Códigos de saída: 0 sucesso; 1 verificação reprovada (nada criado);
2 criação parcial ou falha (ver relatório); 3 erro de configuração ou de conexão.
"""
import argparse
import json
import os
import sys
from dataclasses import dataclass

from app.utils.agendamento_criacao import (
    INDICE_CLIENTE_ATIVO,
    INDICE_HORARIO_BARBEIRO,
    STATUS_ATIVOS,
)
from app.utils.email_normalizacao import INDICE_EMAIL, forma_canonica

VERSAO_MINIMA = (6, 0)
STATUS_LEGADOS = ("na_fila", "aguardando")
INDICE_NAO_COMPARECIMENTO = "uniq_nao_comparecimento_por_agendamento"
# Opções que não alteram a garantia de unicidade. Qualquer outra (collation, sparse, hidden,
# expireAfterSeconds, prepareUnique, weights, ...) impede considerar o índice equivalente.
OPCOES_NEUTRAS = frozenset({"v", "key", "name", "ns", "unique", "partialFilterExpression", "background"})


@dataclass(frozen=True)
class EspecIndice:
    colecao: str
    nome: str
    chaves: tuple          # ((campo, direção), ...)
    tipos: dict            # campo -> tipo BSON esperado
    filtro: dict = None    # partialFilterExpression (None = índice total)

    def opcoes(self):
        opcoes = {"name": self.nome, "unique": True}
        if self.filtro is not None:
            opcoes["partialFilterExpression"] = self.filtro
        return opcoes


INDICES = (
    EspecIndice(
        colecao="agendamentos",
        nome=INDICE_CLIENTE_ATIVO,
        chaves=(("cliente_id", 1),),
        tipos={"cliente_id": "objectId"},
        filtro={"status": {"$in": list(STATUS_ATIVOS)}},
    ),
    EspecIndice(
        colecao="agendamentos",
        nome=INDICE_HORARIO_BARBEIRO,
        chaves=(("barber_id", 1), ("horario", 1)),
        tipos={"barber_id": "objectId", "horario": "date"},
        filtro={"status": "agendado"},
    ),
    EspecIndice(
        colecao="nao_comparecimentos",
        nome=INDICE_NAO_COMPARECIMENTO,
        chaves=(("agendamento_id", 1),),
        tipos={"agendamento_id": "objectId"},
    ),
    # A-02: exige a migração concluída (backend/scripts/normalizar_emails.py).
    EspecIndice(
        colecao="clientes",
        nome=INDICE_EMAIL,
        chaves=(("email", 1),),
        tipos={"email": "string"},
    ),
)


# ------------------------------------------------------------------ normalização
def _normalizar_filtro(valor):
    """Forma canônica de um filtro parcial: {"$eq": x} equivale a x."""
    if isinstance(valor, dict):
        if set(valor) == {"$eq"}:
            return _normalizar_filtro(valor["$eq"])
        return {k: _normalizar_filtro(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_normalizar_filtro(v) for v in valor]
    return valor


def _direcao(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return str(valor)  # índices especiais (ex.: "text", "2dsphere")


def _chaves(chaves):
    return tuple((campo, _direcao(direcao)) for campo, direcao in chaves)


def _assinatura(chaves, unico, filtro):
    return (
        _chaves(chaves),
        bool(unico),
        json.dumps(_normalizar_filtro(filtro), sort_keys=True, default=str) if filtro else None,
    )


def assinatura_espec(espec):
    return _assinatura(espec.chaves, True, espec.filtro)


def assinatura_existente(info):
    return _assinatura(info.get("key", ()), info.get("unique", False), info.get("partialFilterExpression"))


def versao_servidor(db):
    texto = str(db.command("buildInfo").get("version", ""))
    partes = []
    for parte in texto.split(".")[:2]:
        digitos = "".join(ch for ch in parte if ch.isdigit())
        partes.append(int(digitos) if digitos else 0)
    while len(partes) < 2:
        partes.append(0)
    return tuple(partes), texto


# ------------------------------------------------------------------ verificações
def opcoes_adicionais(info):
    return sorted(set(info) - OPCOES_NEUTRAS)


def situacao_indice(espec, existentes):
    """Devolve ("existente"|"ausente"|"conflito", detalhe) para a especificação."""
    alvo = assinatura_espec(espec)
    if espec.nome in existentes:
        info = existentes[espec.nome]
        extras = opcoes_adicionais(info)
        if assinatura_existente(info) == alvo and not extras:
            return "existente", espec.nome
        return "conflito", (f"índice '{espec.nome}' existe com chaves ou opções diferentes"
                            + (f" (opções adicionais: {', '.join(extras)})" if extras else ""))

    for nome, info in existentes.items():
        if _chaves(info.get("key", ())) != alvo[0]:
            continue
        extras = opcoes_adicionais(info)
        if assinatura_existente(info) == alvo and not extras:
            return "existente", nome
        return "conflito", (f"índice '{nome}' usa as mesmas chaves com opções diferentes"
                            + (f" (opções adicionais: {', '.join(extras)})" if extras else ""))

    return "ausente", None


def _com_filtro(espec, extra):
    if not espec.filtro:
        return dict(extra)
    return {"$and": [espec.filtro, extra]}


def problemas_dados(db, espec):
    """Contagens de documentos incompatíveis no escopo do índice (sem valores)."""
    colecao = db[espec.colecao]
    problemas = []

    for campo, tipo in espec.tipos.items():
        ausentes = colecao.count_documents(_com_filtro(espec, {campo: {"$exists": False}}))
        nulos = colecao.count_documents(_com_filtro(espec, {campo: {"$type": "null"}}))
        inesperados = colecao.count_documents(
            _com_filtro(espec, {campo: {"$exists": True, "$not": {"$type": [tipo, "null"]}}})
        )
        for codigo, quantidade in (
            ("campo_ausente", ausentes),
            ("valor_nulo", nulos),
            ("tipo_inesperado", inesperados),
        ):
            if quantidade:
                problemas.append({
                    "codigo": codigo, "indice": espec.nome, "campo": campo, "documentos": quantidade,
                })

    agrupamento = {campo: f"${campo}" for campo, _ in espec.chaves}
    pipeline = [
        {"$match": espec.filtro or {}},
        {"$group": {"_id": agrupamento, "n": {"$sum": 1}}},
        {"$match": {"n": {"$gt": 1}}},
        {"$group": {"_id": None, "grupos": {"$sum": 1}, "documentos": {"$sum": "$n"}}},
    ]
    resumo = next(iter(colecao.aggregate(pipeline)), None)
    if resumo and resumo.get("grupos"):
        problemas.append({
            "codigo": "duplicidade",
            "indice": espec.nome,
            "grupos": int(resumo["grupos"]),
            "documentos": int(resumo["documentos"]),
        })
    return problemas


def problemas_emails(db):
    """A-02: e-mails não normalizados ou inválidos em `clientes` (só contagens)."""
    nao_normalizados = invalidos = 0
    for doc in db["clientes"].find({"email": {"$type": "string"}}, {"email": 1, "_id": 0}):
        valor = doc["email"]
        canonico = forma_canonica(valor)
        if canonico is None:
            invalidos += 1
        elif canonico != valor:
            nao_normalizados += 1
    problemas = []
    if nao_normalizados:
        problemas.append({"codigo": "email_nao_normalizado", "indice": INDICE_EMAIL,
                          "documentos": nao_normalizados})
    if invalidos:
        problemas.append({"codigo": "email_invalido", "indice": INDICE_EMAIL, "documentos": invalidos})
    return problemas


def problemas_estados(db):
    """Estados legados ou desconhecidos em `agendamentos` (contagem por estado)."""
    conhecidos = list(STATUS_ATIVOS) + list(STATUS_LEGADOS)
    problemas = []
    for estado in STATUS_LEGADOS:
        quantidade = db["agendamentos"].count_documents({"status": estado})
        if quantidade:
            problemas.append({"codigo": "estado_legado", "estado": estado, "documentos": quantidade})
    desconhecidos = db["agendamentos"].count_documents({"status": {"$nin": conhecidos}})
    if desconhecidos:
        problemas.append({"codigo": "estado_desconhecido", "documentos": desconhecidos})
    return problemas


def verificar(db, indices=INDICES):
    relatorio = {"versao": None, "indices": [], "problemas": []}

    versao, texto = versao_servidor(db)
    relatorio["versao"] = texto
    if versao < VERSAO_MINIMA:
        relatorio["problemas"].append({
            "codigo": "versao_incompativel",
            "minima": ".".join(map(str, VERSAO_MINIMA)),
        })
        return relatorio

    relatorio["problemas"].extend(problemas_estados(db))

    for espec in indices:
        situacao, detalhe = situacao_indice(espec, db[espec.colecao].index_information())
        relatorio["indices"].append({"indice": espec.nome, "colecao": espec.colecao, "situacao": situacao})
        if situacao == "conflito":
            relatorio["problemas"].append({"codigo": "conflito_indice", "indice": espec.nome, "detalhe": detalhe})
        elif situacao == "ausente":
            relatorio["problemas"].extend(problemas_dados(db, espec))
            if espec.nome == INDICE_EMAIL:
                relatorio["problemas"].extend(problemas_emails(db))
    return relatorio


# ------------------------------------------------------------------ criação
def aplicar(db, indices=INDICES):
    """Verifica e, sem problemas, cria os índices ausentes; para na primeira falha."""
    relatorio = verificar(db, indices)
    relatorio.update({"criados": [], "ja_existentes": [], "falha": None, "nao_tentados": []})

    if relatorio["problemas"]:
        relatorio["resultado"] = "abortado"
        return relatorio

    pendentes = [e for e, item in zip(indices, relatorio["indices"]) if item["situacao"] == "ausente"]
    relatorio["ja_existentes"] = [
        item["indice"] for item in relatorio["indices"] if item["situacao"] == "existente"
    ]

    for posicao, espec in enumerate(pendentes):
        try:
            db[espec.colecao].create_index(list(espec.chaves), **espec.opcoes())
        except Exception as erro:  # registra a falha sem a mensagem (pode conter valores)
            relatorio["falha"] = {
                "indice": espec.nome,
                "erro": type(erro).__name__,
                "codigo": getattr(erro, "code", None),
            }
            relatorio["nao_tentados"] = [e.nome for e in pendentes[posicao + 1:]]
            relatorio["resultado"] = "parcial" if relatorio["criados"] else "falha"
            return relatorio
        relatorio["criados"].append(espec.nome)

    # Conferência final: todos os índices previstos presentes com as opções esperadas.
    try:
        faltando = [
            espec.nome
            for espec in indices
            if situacao_indice(espec, db[espec.colecao].index_information())[0] != "existente"
        ]
    except Exception as erro:  # conferência indisponível: não declara sucesso
        relatorio["falha"] = {"indice": None, "erro": "conferencia_indisponivel", "codigo": type(erro).__name__}
        relatorio["resultado"] = "parcial" if relatorio["criados"] else "falha"
        return relatorio
    if faltando:
        relatorio["falha"] = {"indice": ",".join(faltando), "erro": "conferencia_final", "codigo": None}
        relatorio["resultado"] = "parcial" if relatorio["criados"] else "falha"
        return relatorio

    relatorio["resultado"] = "sucesso"
    return relatorio


def codigo_saida(relatorio):
    resultado = relatorio.get("resultado")
    if resultado is None:  # somente verificação
        return 1 if relatorio["problemas"] else 0
    return {"sucesso": 0, "abortado": 1}.get(resultado, 2)


def main(argv=None, environ=None):
    parser = argparse.ArgumentParser(description="Índices de integridade do BarberFlow (A-03).")
    parser.add_argument("--banco", required=True, help="nome do banco (obrigatório, sem valor padrão)")
    parser.add_argument("--aplicar", action="store_true", help="cria os índices ausentes após a verificação")
    args = parser.parse_args(argv)

    url = (os.environ if environ is None else environ).get("MONGO_URL", "").strip()
    if not url:
        print(json.dumps({"erro": "MONGO_URL não definida"}, ensure_ascii=False))
        return 3

    from pymongo import MongoClient  # importação tardia: nada conecta na importação do módulo

    cliente = None
    try:
        cliente = MongoClient(url, serverSelectionTimeoutMS=10000)
        db = cliente[args.banco]
        relatorio = aplicar(db) if args.aplicar else verificar(db)
    except Exception as erro:  # sem mensagem: pode conter a URL ou dados do servidor
        print(json.dumps({
            "erro": "falha de conexão ou execução; confira os índices antes de repetir",
            "tipo": type(erro).__name__,
        }, ensure_ascii=False))
        return 3
    finally:
        if cliente is not None:
            cliente.close()

    relatorio["banco"] = args.banco
    print(json.dumps(relatorio, ensure_ascii=False, indent=2, default=str))
    return codigo_saida(relatorio)


if __name__ == "__main__":
    sys.exit(main())
