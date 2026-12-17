"""Índice único parcial de ``clientes.google_sub`` (Google Identity).

Script dedicado, independente e idempotente; não importa nem altera ``scripts/indices_integridade.py``.
Não conecta ao banco na importação.

Especificação: chave ``{google_sub: 1}``, ``unique: true``, ``partialFilterExpression``
``{google_sub: {$type: "string"}}`` (documentos sem ``google_sub`` não participam).

Uso (diretório ``backend``), somente com autorização e contra banco explicitamente escolhido:

    MONGO_URL=<url> python -m scripts.indice_google_sub --banco <nome>          # inspeção (padrão)
    MONGO_URL=<url> python -m scripts.indice_google_sub --banco <nome> \\
        --aplicar --confirmar-indice uniq_clientes_google_sub                   # criação

Inspeção: estado do índice e contagens de anomalias em ``clientes.google_sub`` (valores não
textuais, inclusive arrays, que o filtro parcial ``$type: "string"`` alcançaria; textos fora do formato aceito pela aplicação, valores repetidos). Nunca exibe valores
de documentos nem a URL. O script não lê senhas, não altera documentos e não remove, substitui
nem modifica índices existentes.

Aplicação: exige ``--aplicar`` E ``--confirmar-indice`` com o nome exato do índice; é abortada
se o índice relacionado divergir (mesmo nome ou mesma chave com outras opções) ou se houver
qualquer anomalia. Índice já conforme: nada é criado.

Códigos de saída: 0 conforme (ou criado e conferido); 1 ausente/anomalias na inspeção, divergente
ou aplicação abortada; 2 falha na criação ou conferência; 3 erro de configuração ou de conexão.
"""
import argparse
import json
import os
import sys
from collections import Counter

from app.utils.login_google import sub_valido

COLECAO = "clientes"
CAMPO = "google_sub"
INDICE = "uniq_clientes_google_sub"
FILTRO_PARCIAL = {CAMPO: {"$type": "string"}}
OPCOES_NEUTRAS = frozenset({"v", "key", "name", "ns", "unique", "partialFilterExpression", "background"})


def _chaves(info):
    return tuple((campo, int(direcao)) for campo, direcao in dict(info.get("key", {})).items())


def _filtro_conforme(filtro):
    if not isinstance(filtro, dict) or set(filtro) != {CAMPO}:
        return False
    cond = filtro[CAMPO]
    return isinstance(cond, dict) and set(cond) == {"$type"} and cond["$type"] in ("string", 2)


def situacao(indices):
    """``indices``: resultado de ``index_information()``. Devolve (estado, detalhes)."""
    esperado = ((CAMPO, 1),)
    detalhes = []
    conforme = False
    for nome, info in indices.items():
        mesma_chave = _chaves(info) == esperado
        if nome != INDICE and not mesma_chave:
            continue
        extras = sorted(set(info) - OPCOES_NEUTRAS)
        ok = (nome == INDICE and mesma_chave and info.get("unique") is True
              and _filtro_conforme(info.get("partialFilterExpression")) and not extras)
        detalhes.append({
            "nome": nome,
            "chaves": [list(c) for c in _chaves(info)],
            "unique": info.get("unique", False),
            "parcial_conforme": _filtro_conforme(info.get("partialFilterExpression")),
            "opcoes_adicionais": extras,
            "conforme": ok,
        })
        conforme = conforme or ok
    if any(not d["conforme"] for d in detalhes):
        return "divergente", detalhes
    return ("conforme" if conforme else "ausente"), detalhes


def anomalias(colecao):
    """Somente contagens; nenhum valor é devolvido."""
    # Classificação em Python: no MongoDB, {$type: "string"} também casa arrays que contêm strings.
    nao_textuais = 0
    contagem = Counter()
    fora_do_formato = 0
    for doc in colecao.find({CAMPO: {"$exists": True}}, {CAMPO: 1, "_id": 0}):
        valor = doc.get(CAMPO)
        if type(valor) is not str:
            nao_textuais += 1          # inclui arrays, nulos, números e subdocumentos
            continue
        contagem[valor] += 1
        if not sub_valido(valor):
            fora_do_formato += 1
    repetidos = [n for n in contagem.values() if n > 1]
    return {
        "com_google_sub_textual": sum(contagem.values()),
        "nao_textuais": nao_textuais,
        "fora_do_formato": fora_do_formato,
        "grupos_repetidos": len(repetidos),
        "documentos_em_grupos_repetidos": sum(repetidos),
    }


def _ha_anomalias(a):
    return bool(a["nao_textuais"] or a["fora_do_formato"] or a["grupos_repetidos"])


def inspecionar(db):
    colecao = db[COLECAO]
    estado, detalhes = situacao(colecao.index_information())
    return {
        "colecao": COLECAO,
        "indice": INDICE,
        "estado": estado,
        "indices_relacionados": detalhes,
        "anomalias": anomalias(colecao),
        "documentos": colecao.estimated_document_count(),
    }


def aplicar(db):
    relatorio = inspecionar(db)
    if relatorio["estado"] == "divergente":
        relatorio["resultado"] = "abortado"
        relatorio["motivo"] = "indice_divergente"
        return relatorio
    if _ha_anomalias(relatorio["anomalias"]):
        relatorio["resultado"] = "abortado"
        relatorio["motivo"] = "anomalias"
        return relatorio
    if relatorio["estado"] == "ausente":
        try:
            db[COLECAO].create_index([(CAMPO, 1)], name=INDICE, unique=True,
                                     partialFilterExpression=FILTRO_PARCIAL)
        except Exception as erro:  # sem mensagem: pode conter dados do servidor ou valores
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
        ok = relatorio["estado"] == "conforme" and not _ha_anomalias(relatorio["anomalias"])
        return 0 if ok else 1
    return {"sucesso": 0, "abortado": 1}.get(resultado, 2)


def main(argv=None, environ=None, cliente_fabrica=None):
    parser = argparse.ArgumentParser(description="Índice único parcial de clientes.google_sub.",
                                     allow_abbrev=False)
    parser.add_argument("--banco", required=True, help="nome do banco (obrigatório, sem valor padrão)")
    parser.add_argument("--aplicar", action="store_true", help="cria o índice se ausente")
    parser.add_argument("--confirmar-indice", default="", help=f"obrigatório com --aplicar: {INDICE}")
    args = parser.parse_args(argv)

    if args.aplicar and args.confirmar_indice != INDICE:
        print(json.dumps({"erro": "aplicação não confirmada (--confirmar-indice)"}, ensure_ascii=False))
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
