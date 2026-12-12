"""Migração de normalização de e-mail da coleção `clientes` (A-02, RN-AUT-03).

Uso (diretório `backend`, com MONGO_URL apontando para o banco autorizado):

    python -m scripts.normalizar_emails --banco NOME            # conferência (somente leitura)
    python -m scripts.normalizar_emails --banco NOME --aplicar  # normaliza, se nada impedir

Regras:
- não conecta ao banco durante a importação; não carrega `.env`;
- a conferência não escreve nada;
- aborta antes de qualquer alteração se houver campo ausente, nulo, de tipo
  inesperado, formato inválido ou colisão após a normalização;
- cada atualização é condicionada a `_id` e ao valor anterior e grava, na mesma
  operação atômica, o e-mail canônico e a marca `email_normalizado_a02: true`
  (o endereço anterior não é guardado; a marca nunca é removida). Nada mais é
  alterado (IDs, perfis, permissões, relacionamentos e históricos —
  inclusive `desistencias` — não são tocados); nenhuma conta é excluída ou mesclada;
- `matched_count`/`modified_count` são conferidos; divergência é registrada como
  conflito concorrente e o resultado é "parcial" (ou "falha");
- conferência final antes de declarar sucesso; idempotente;
- relatórios só com contagens: nenhum e-mail, ID ou valor de documento.

Produção (requisito futuro; nada disto foi executado): somente após RM-F0-02 e
autorização específica, nesta ordem: (1) bloquear acessos e gravações em
`clientes` (cadastro, login, login com Google, criação de barbeiro e de admin);
(2) conferir os dados e resolver colisões mediante autorização; (3) executar a
migração; (4) criar e verificar os índices (`backend/scripts/indices_integridade.py`);
(5) implantar a versão compatível; (6) validar antes de liberar o acesso.

Códigos de saída: 0 sucesso (ou conferência sem pendências); 1 conferência com
pendências ou abortado; 2 parcial ou falha; 3 erro de configuração ou conexão.
"""
import argparse
import json
import os
import sys

from app.utils.email_normalizacao import forma_canonica
from app.utils.login_google import MARCA_MIGRACAO

COLECAO = "clientes"


def analisar(db):
    """Somente leitura. Devolve (relatorio, alteracoes[(_id, antigo, novo)])."""
    colecao = db[COLECAO]
    contagens = {
        "documentos": 0,
        "normalizados": 0,
        "a_normalizar": 0,
        "campo_ausente": colecao.count_documents({"email": {"$exists": False}}),
        "valor_nulo": colecao.count_documents({"email": {"$type": "null"}}),
        "tipo_inesperado": colecao.count_documents(
            {"email": {"$exists": True, "$not": {"$type": ["string", "null"]}}}
        ),
        "formato_invalido": 0,
    }
    alteracoes = []
    por_destino = {}
    for doc in colecao.find({"email": {"$type": "string"}}, {"email": 1}):
        contagens["documentos"] += 1
        antigo = doc["email"]
        novo = forma_canonica(antigo)
        if novo is None:
            contagens["formato_invalido"] += 1
            continue
        por_destino[novo] = por_destino.get(novo, 0) + 1
        if novo == antigo:
            contagens["normalizados"] += 1
        else:
            contagens["a_normalizar"] += 1
            alteracoes.append((doc["_id"], antigo, novo))

    grupos = [n for n in por_destino.values() if n > 1]
    problemas = []
    for codigo in ("campo_ausente", "valor_nulo", "tipo_inesperado", "formato_invalido"):
        if contagens[codigo]:
            problemas.append({"codigo": codigo, "documentos": contagens[codigo]})
    if grupos:
        problemas.append({"codigo": "colisao", "grupos": len(grupos), "documentos": sum(grupos)})
    return {"contagens": contagens, "problemas": problemas}, alteracoes


def verificar(db):
    relatorio, _ = analisar(db)
    return relatorio


def aplicar(db):
    relatorio, alteracoes = analisar(db)
    relatorio.update({"atualizados": 0, "conflitos_concorrentes": 0, "falha": None})

    if relatorio["problemas"]:
        relatorio["resultado"] = "abortado"
        return relatorio

    colecao = db[COLECAO]
    for _id, antigo, novo in alteracoes:
        try:
            r = colecao.update_one({"_id": _id, "email": antigo}, {"$set": {"email": novo, MARCA_MIGRACAO: True}})
        except Exception as erro:  # sem a mensagem (pode conter valores)
            relatorio["falha"] = {"erro": type(erro).__name__, "codigo": getattr(erro, "code", None)}
            relatorio["resultado"] = "parcial" if relatorio["atualizados"] else "falha"
            return relatorio
        if r.matched_count == 1 and r.modified_count == 1:
            relatorio["atualizados"] += 1
        else:  # documento alterado ou removido por outra operação
            relatorio["conflitos_concorrentes"] += 1

    # Conferência final.
    try:
        final, pendentes = analisar(db)
    except Exception as erro:
        relatorio["falha"] = {"erro": "conferencia_indisponivel", "codigo": type(erro).__name__}
        relatorio["resultado"] = "parcial" if relatorio["atualizados"] else "falha"
        return relatorio
    relatorio["conferencia_final"] = final
    if relatorio["conflitos_concorrentes"] or pendentes or final["problemas"]:
        relatorio["resultado"] = "parcial" if relatorio["atualizados"] else "falha"
        return relatorio

    relatorio["resultado"] = "sucesso"
    return relatorio


def codigo_saida(relatorio):
    resultado = relatorio.get("resultado")
    if resultado is None:
        return 1 if relatorio["problemas"] or relatorio["contagens"]["a_normalizar"] else 0
    return {"sucesso": 0, "abortado": 1}.get(resultado, 2)


def main(argv=None, environ=None):
    parser = argparse.ArgumentParser(description="Normalização de e-mail (A-02).")
    parser.add_argument("--banco", required=True, help="nome do banco (obrigatório, sem valor padrão)")
    parser.add_argument("--aplicar", action="store_true", help="normaliza após a conferência")
    args = parser.parse_args(argv)

    url = (os.environ if environ is None else environ).get("MONGO_URL", "").strip()
    if not url:
        print(json.dumps({"erro": "MONGO_URL ausente"}))
        return 3

    from pymongo import MongoClient  # importação tardia: nada conecta na importação do módulo

    cliente = None
    try:
        cliente = MongoClient(url, serverSelectionTimeoutMS=5000)
        db = cliente[args.banco]
        relatorio = aplicar(db) if args.aplicar else verificar(db)
    except Exception as erro:
        print(json.dumps({"erro": "conexao_ou_execucao", "tipo": type(erro).__name__}))
        return 3
    finally:
        if cliente is not None:
            cliente.close()

    print(json.dumps(relatorio, ensure_ascii=False, indent=2, default=str))
    return codigo_saida(relatorio)


if __name__ == "__main__":
    sys.exit(main())
