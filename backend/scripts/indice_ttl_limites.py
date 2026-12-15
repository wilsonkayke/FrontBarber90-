"""Índice TTL da coleção de contadores do limitador de taxa (M-08).

Script dedicado, declarativo e idempotente; não altera ``scripts/indices_integridade.py`` nem
os índices de integridade (A-02/A-03). Não conecta ao banco na importação.

O TTL serve apenas para LIMPEZA dos contadores vencidos: a liberação de uma nova janela não
depende dele (a janela faz parte do ``_id`` do contador; ver ``app/utils/rate_limit.py``).

Uso (diretório ``backend``), somente com autorização e contra banco explicitamente escolhido:

    MONGO_URL=<url> python -m scripts.indice_ttl_limites --banco <nome>        # inspeção
    MONGO_URL=<url> python -m scripts.indice_ttl_limites --banco <nome> \\
        --aplicar --confirmar-colecao limites_taxa                              # criação

A aplicação exige ``--aplicar`` E ``--confirmar-colecao`` com o nome exato da coleção.
O script só opera na coleção ``limites_taxa``: não lê, cria, modifica nem remove documentos,
não remove nem altera índices existentes. Índice com o mesmo nome ou a mesma chave e opções
diferentes é relatado como divergente e nada é criado. O relatório contém apenas nomes,
opções e contagens; nunca valores de documentos nem a URL.

Códigos de saída: 0 conforme (ou criado e conferido); 1 ausente na inspeção ou divergente;
2 falha na criação ou conferência; 3 erro de configuração ou de conexão.
"""
import argparse
import json
import os
import sys

from app.utils.rate_limit import COLECAO_LIMITES, INDICE_TTL

CAMPO = "expira_em"
EXPIRA_APOS = 0
# Opções que não alteram o comportamento do TTL; qualquer outra (partialFilterExpression,
# sparse, hidden, collation, unique, ...) impede considerar o índice equivalente.
OPCOES_NEUTRAS = frozenset({"v", "key", "name", "ns", "expireAfterSeconds", "background"})


def _chaves(info):
    return tuple((campo, int(direcao)) for campo, direcao in dict(info.get("key", {})).items())


def situacao(indices):
    """``indices``: resultado de ``index_information()``. Devolve (estado, detalhes)."""
    esperado = ((CAMPO, 1),)
    detalhes = []
    conforme = False
    for nome, info in indices.items():
        mesma_chave = _chaves(info) == esperado
        if nome != INDICE_TTL and not mesma_chave:
            continue
        extras = sorted(set(info) - OPCOES_NEUTRAS)
        expira = info.get("expireAfterSeconds")
        ok = (nome == INDICE_TTL and mesma_chave and type(expira) in (int, float)
              and expira == EXPIRA_APOS and not extras)
        detalhes.append({
            "nome": nome,
            "chaves": [list(c) for c in _chaves(info)],
            "expireAfterSeconds": expira,
            "opcoes_adicionais": extras,
            "conforme": ok,
        })
        conforme = conforme or ok
    if any(not d["conforme"] for d in detalhes):
        return "divergente", detalhes
    return ("conforme" if conforme else "ausente"), detalhes


def inspecionar(db):
    colecao = db[COLECAO_LIMITES]
    estado, detalhes = situacao(colecao.index_information())
    return {
        "colecao": COLECAO_LIMITES,
        "indice": INDICE_TTL,
        "estado": estado,
        "indices_relacionados": detalhes,
        "documentos": colecao.estimated_document_count(),
    }


def aplicar(db):
    relatorio = inspecionar(db)
    if relatorio["estado"] == "divergente":
        relatorio["resultado"] = "abortado"
        return relatorio
    if relatorio["estado"] == "ausente":
        try:
            db[COLECAO_LIMITES].create_index([(CAMPO, 1)], name=INDICE_TTL, expireAfterSeconds=EXPIRA_APOS)
        except Exception as erro:  # sem mensagem: pode conter dados do servidor
            relatorio["resultado"] = "falha"
            relatorio["tipo_erro"] = type(erro).__name__
            return relatorio
    depois = inspecionar(db)
    relatorio["estado_depois"] = depois["estado"]
    relatorio["resultado"] = "sucesso" if depois["estado"] == "conforme" else "falha"
    return relatorio


def codigo_saida(relatorio):
    resultado = relatorio.get("resultado")
    if resultado is None:
        return 0 if relatorio["estado"] == "conforme" else 1
    return {"sucesso": 0, "abortado": 1}.get(resultado, 2)


def main(argv=None, environ=None, cliente_fabrica=None):
    parser = argparse.ArgumentParser(description="Índice TTL dos contadores do limitador (M-08).")
    parser.add_argument("--banco", required=True, help="nome do banco (obrigatório, sem valor padrão)")
    parser.add_argument("--aplicar", action="store_true", help="cria o índice se ausente")
    parser.add_argument("--confirmar-colecao", default="", help=f"obrigatório com --aplicar: {COLECAO_LIMITES}")
    args = parser.parse_args(argv)

    if args.aplicar and args.confirmar_colecao != COLECAO_LIMITES:
        print(json.dumps({"erro": "aplicação não confirmada (--confirmar-colecao)"}, ensure_ascii=False))
        return 3

    url = (os.environ if environ is None else environ).get("MONGO_URL", "").strip()
    if not url:
        print(json.dumps({"erro": "MONGO_URL não definida"}, ensure_ascii=False))
        return 3

    if cliente_fabrica is None:
        from pymongo import MongoClient  # importação tardia: nada conecta na importação do módulo

        def cliente_fabrica(endereco):
            return MongoClient(endereco, serverSelectionTimeoutMS=10000)

    cliente = None
    try:
        cliente = cliente_fabrica(url)
        db = cliente[args.banco]
        relatorio = aplicar(db) if args.aplicar else inspecionar(db)
    except Exception as erro:  # sem mensagem: pode conter a URL ou dados do servidor
        print(json.dumps({"erro": "falha de conexão ou execução", "tipo": type(erro).__name__},
                         ensure_ascii=False))
        return 3
    finally:
        if cliente is not None:
            cliente.close()

    relatorio["banco"] = args.banco
    print(json.dumps(relatorio, ensure_ascii=False, indent=2, default=str))
    return codigo_saida(relatorio)


if __name__ == "__main__":
    sys.exit(main())
