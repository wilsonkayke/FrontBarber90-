"""Tratamento global e seguro dos erros de validação (R08.2.4).

A resposta 422 padrão do FastAPI inclui o valor recebido ("input") e o contexto ("ctx") de cada erro, o que ecoava
senhas e tokens ao cliente. Este tratador preserva o status 422 e "detail" como lista, mas devolve somente
loc, msg e type. Se a mensagem (inclusive de validadores personalizados) contiver qualquer texto recebido na
requisição, ela é substituída por uma mensagem genérica. Nada é registrado em log.
"""
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

MENSAGEM_GENERICA = "Valor inválido."
_TAMANHO_MINIMO = 3


def _textos_recebidos(valor, saida):
    if isinstance(valor, (bytes, bytearray)):
        valor = bytes(valor).decode("utf-8", errors="ignore")
    if isinstance(valor, str):
        if len(valor) >= _TAMANHO_MINIMO:
            saida.add(valor)
    elif isinstance(valor, dict):
        for item in valor.values():
            _textos_recebidos(item, saida)
    elif isinstance(valor, (list, tuple, set)):
        for item in valor:
            _textos_recebidos(item, saida)


def sanitizar_erros(erros, corpo=None):
    """Lista de erros apenas com loc, msg e type, sem valores recebidos."""
    recebidos = set()
    _textos_recebidos(corpo, recebidos)
    for erro in erros:
        _textos_recebidos(erro.get("input"), recebidos)
    saida = []
    for erro in erros:
        msg = str(erro.get("msg", ""))
        if not msg or any(texto in msg for texto in recebidos):
            msg = MENSAGEM_GENERICA
        saida.append({
            "loc": [p if isinstance(p, (str, int)) else str(p) for p in erro.get("loc", ())],
            "msg": msg,
            "type": str(erro.get("type", "")),
        })
    return saida


async def tratar_erro_validacao(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": sanitizar_erros(exc.errors(), exc.body)})
