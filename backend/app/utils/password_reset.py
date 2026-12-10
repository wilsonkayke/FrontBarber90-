"""Recuperação de senha (A-01).

- O token de redefinição nunca é registrado em log nem devolvido na resposta HTTP.
- O link usa a URL do frontend configurada em FRONTEND_URL (https; http só para localhost).
- O e-mail vai para o endereço solicitado (cadastrado).
- Resposta genérica idêntica para contas existentes e inexistentes.
- Uso único: cada solicitação grava no usuário o hash de um identificador aleatório (jti), o que
  invalida os tokens anteriores; a troca de senha consome o identificador numa única operação
  atômica (find_one_and_update), de modo que, entre usos concorrentes, só um é aceito.
- Expiração e finalidade exclusiva são verificadas pelo jwt_handler (claim "type" e "exp").
As coleções e o envio são recebidos por parâmetro (sem acesso ao banco na importação).
"""
import hashlib
import logging
import os
import secrets
from urllib.parse import quote, urlsplit

from bson import ObjectId
from bson.errors import InvalidId

from app.utils.jwt_handler import create_reset_token, verify_reset_claims

logger = logging.getLogger(__name__)

MENSAGEM_GENERICA = "Se o e-mail estiver cadastrado, um link de redefinição será enviado."
CAMPO_JTI = "reset_senha_jti_hash"


class TokenRedefinicaoInvalido(Exception):
    """Token ausente, expirado, de outra finalidade, já usado ou substituído."""


class SenhasDivergentes(Exception):
    """nova_senha e confirmar_senha diferentes."""


def frontend_url(environ=None):
    """URL base confiável do frontend ou None se ausente/inválida."""
    valor = (os.environ if environ is None else environ).get("FRONTEND_URL", "").strip()
    try:
        partes = urlsplit(valor)
    except ValueError:
        return None
    local = partes.hostname in ("localhost", "127.0.0.1")
    if not partes.hostname or not (partes.scheme == "https" or (partes.scheme == "http" and local)):
        return None
    if partes.query or partes.fragment or partes.username or partes.password:
        return None
    return valor.rstrip("/")


def _hash_jti(jti):
    return hashlib.sha256(jti.encode("utf-8")).hexdigest()


def solicitar_redefinicao(email, users, enviar, environ=None):
    """Fluxo de 'esqueci minha senha'. Sempre devolve a mesma resposta genérica."""
    resposta = {"msg": MENSAGEM_GENERICA}
    email = email.strip().lower()
    usuario = users.find_one({"email": email}, {"_id": 1})
    if not usuario:
        return resposta
    base = frontend_url(environ)
    if base is None:
        logger.error("Redefinição de senha indisponível: FRONTEND_URL ausente ou inválida.")
        return resposta
    jti = secrets.token_urlsafe(32)
    # Grava o novo identificador (invalida tokens anteriores) ANTES de emitir o token.
    users.update_one({"_id": usuario["_id"]}, {"$set": {CAMPO_JTI: _hash_jti(jti)}})
    token = create_reset_token(str(usuario["_id"]), jti)
    link = f"{base}/reset-password?token={quote(token, safe='')}"
    try:
        enviar(email, link)
    except Exception as exc:  # noqa: BLE001 - registrado sem dados sensíveis; resposta continua genérica
        logger.error("Falha no envio do e-mail de redefinição de senha (%s).", type(exc).__name__)
    return resposta


def redefinir_senha(token, nova_senha, confirmar_senha, users, gerar_hash):
    """Troca a senha consumindo o token numa única operação atômica.

    Ordem: senhas iguais -> token válido (assinatura, finalidade, validade, jti) -> jti ainda vigente
    (pré-verificação, evita o custo do hash para tokens usados ou substituídos) -> hash -> troca atômica
    condicionada ao jti (a pré-verificação não substitui a condição atômica).
    Lança SenhasDivergentes ou TokenRedefinicaoInvalido.
    """
    if not isinstance(nova_senha, str) or nova_senha != confirmar_senha:
        raise SenhasDivergentes()
    claims = verify_reset_claims(token)
    if not claims:
        raise TokenRedefinicaoInvalido()
    user_id, jti = claims
    try:
        oid = ObjectId(user_id)
    except (InvalidId, TypeError):
        raise TokenRedefinicaoInvalido() from None
    filtro = {"_id": oid, CAMPO_JTI: _hash_jti(jti)}
    if users.find_one(filtro, {"_id": 1}) is None:
        raise TokenRedefinicaoInvalido()
    nova_senha_hash = gerar_hash(nova_senha)
    atualizado = users.find_one_and_update(
        filtro,
        {"$set": {"senha": nova_senha_hash}, "$unset": {CAMPO_JTI: ""}},
    )
    if atualizado is None:
        raise TokenRedefinicaoInvalido()
