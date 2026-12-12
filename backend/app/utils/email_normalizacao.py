"""Normalização de e-mail (A-02, RN-AUT-03).

Política de identidade do BarberFlow: remover espaços nas extremidades e
converter para minúsculas (``str.lower``; não ``casefold``). Pontos, sinais de
adição e demais caracteres são preservados. A validação de formato continua a
cargo do ``EmailStr`` (email-validator); ``validar_e_normalizar`` aplica a mesma
validação a valores que não passam por um schema (ex.: login com Google).

Este módulo não acessa banco nem rede.
"""

from email_validator import EmailNotValidError, validate_email

from app.utils.agendamento_criacao import _PADRAO_INDICE


class EmailInvalido(ValueError):
    """Endereço ausente, de tipo inesperado ou com formato inválido."""


def normalizar_email(valor):
    """Retorna ``valor.strip().lower()``. Idempotente."""
    if not isinstance(valor, str):
        raise EmailInvalido("E-mail inválido.")
    return valor.strip().lower()


def email_valido(valor):
    """Valida o formato sem consultar DNS (mesmo critério do ``EmailStr``)."""
    if not isinstance(valor, str) or not valor:
        return False
    try:
        validate_email(valor, check_deliverability=False)
    except EmailNotValidError:
        return False
    return True


def validar_e_normalizar(valor):
    """Forma canônica única (schemas, Google, migração e índices).

    `strip()`, validação e forma `normalized` do email-validator (Unicode NFC,
    domínio normalizado), seguida de `lower()`. Confirma que o resultado continua
    válido e estável (idempotente).
    """
    texto = normalizar_email(valor)
    try:
        canonico = validate_email(texto, check_deliverability=False).normalized.lower()
        estavel = validate_email(canonico, check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        raise EmailInvalido("E-mail inválido.") from None
    if estavel != canonico:
        raise EmailInvalido("E-mail inválido.")
    return canonico


def forma_canonica(valor):
    """Forma canônica ou None (inválido). Para verificações em lote, sem exceção."""
    try:
        return validar_e_normalizar(valor)
    except EmailInvalido:
        return None


# Índice único de clientes.email (criado por backend/scripts/indices_integridade.py).
INDICE_EMAIL = "uniq_email_usuario"
MSG_DUPLICIDADE_GENERICA = "Não foi possível concluir o cadastro. Tente novamente."


def duplicidade_de_email(erro):
    """True somente se o índice violado for o de e-mail.

    Prioriza `keyPattern`; na falta dele, extrai o nome do índice com o mesmo
    padrão da A-04 (`index: <nome> dup key`), sem busca por substring. Resultado
    inconclusivo devolve False (a rota responde conflito genérico).
    """
    detalhes = getattr(erro, "details", None) or {}
    chaves = detalhes.get("keyPattern")
    if isinstance(chaves, dict) and chaves:
        return tuple(chaves) == ("email",)
    achado = _PADRAO_INDICE.search(str(detalhes.get("errmsg", "")))
    return bool(achado) and achado.group(1) == INDICE_EMAIL
