"""Recuperação de senha (A-01).

- O token de redefinição nunca é registrado em log nem devolvido na resposta HTTP.
- O link usa a URL do frontend configurada em FRONTEND_URL (https; http só para localhost).
- O e-mail vai para o endereço solicitado (cadastrado).
- Resposta genérica idêntica para contas existentes e inexistentes.
- OB-15: a rota usa agendar_redefinicao: consulta, gravação e envio ocorrem em threads próprias, depois
  da resposta; o tempo de resposta não depende de a conta existir e o event loop não é bloqueado.
- Uso único: cada solicitação grava no usuário o hash de um identificador aleatório (jti), o que
  invalida os tokens anteriores; a troca de senha consome o identificador numa única operação
  atômica (find_one_and_update), de modo que, entre usos concorrentes, só um é aceito.
- Expiração e finalidade exclusiva são verificadas pelo jwt_handler (claim "type" e "exp").
- Conta exclusivamente Google (vinculada ao Google e sem credencial de senha reconhecida, isto é, sem hash
  bcrypt estruturalmente válido; R09): nenhum token é gerado
  nem enviado, para não criar uma credencial de senha (Google Identity, D-G3); resposta idêntica.
  A efetivação também recusa essas contas, na mesma condição atômica do jti (FILTRO_PODE_REDEFINIR),
  inclusive para tokens emitidos antes desta regra ou se a conta mudar durante a redefinição.
As coleções e o envio são recebidos por parâmetro (sem acesso ao banco na importação).
"""
import hashlib
import logging
import os
import re
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlsplit

from bson import ObjectId
from bson.errors import InvalidId

from app.utils.jwt_handler import create_reset_token, verify_reset_claims

logger = logging.getLogger(__name__)

MENSAGEM_GENERICA = "Se o e-mail estiver cadastrado, um link de redefinição será enviado."
CAMPO_JTI = "reset_senha_jti_hash"

# OB-15: fila em memória e limitada. Pedidos pendentes se perdem se o processo for encerrado.
MAX_PENDENTES = 20
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="redefinicao")
_vagas = threading.BoundedSemaphore(MAX_PENDENTES)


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


# R09: credencial de senha reconhecida = hash bcrypt estruturalmente válido, como o Passlib o gera e o
# aceita sem correção: identificador $2a$, $2b$ ou $2y$; custo de dois dígitos 04-31; 22 caracteres de salt
# e 31 de checksum no alfabeto bcrypt, com os bits de preenchimento do último caractere de cada parte zerados.
# Só a estrutura é verificada (sem bcrypt). Ancoragem: fullmatch no Python e \z no MongoDB (no PCRE, "$"
# também casaria antes de uma quebra de linha final).
_BCRYPT = (r"\$2[aby]\$(?:0[4-9]|[12][0-9]|3[01])\$"
           r"[./A-Za-z0-9]{21}[.Oeu][./A-Za-z0-9]{30}[.CGKOSWaeimquy26]")
_BCRYPT_RE = re.compile(_BCRYPT)
BCRYPT_REGEX_MONGO = "^" + _BCRYPT + r"\z"

# Condição MongoDB equivalente a "não somente_google": senha textual (não array) com hash bcrypt
# reconhecido OU conta sem vínculo Google (google_auth diferente de true e sem google_sub).
FILTRO_PODE_REDEFINIR = {"$or": [
    {"senha": {"$type": "string", "$regex": BCRYPT_REGEX_MONGO, "$not": {"$type": "array"}}},
    {"google_auth": {"$ne": True}, "google_sub": {"$exists": False}},
]}


def credencial_reconhecida(senha):
    """Hash bcrypt estruturalmente válido (não comprova a senha; não executa bcrypt)."""
    return isinstance(senha, str) and _BCRYPT_RE.fullmatch(senha) is not None


def somente_google(usuario):
    """Conta vinculada ao Google (google_auth ou google_sub) e sem credencial de senha reconhecida."""
    vinculada = usuario.get("google_auth") is True or "google_sub" in usuario
    return vinculada and not credencial_reconhecida(usuario.get("senha"))


def _hash_jti(jti):
    return hashlib.sha256(jti.encode("utf-8")).hexdigest()


def solicitar_redefinicao(email, users, enviar, environ=None):
    """Fluxo de 'esqueci minha senha'. Sempre devolve a mesma resposta genérica."""
    resposta = {"msg": MENSAGEM_GENERICA}
    email = email.strip().lower()
    usuario = users.find_one({"email": email}, {"_id": 1, "senha": 1, "google_auth": 1, "google_sub": 1})
    if not usuario:
        return resposta
    if somente_google(usuario):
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


def _redefinir_em_segundo_plano(email, users, enviar, environ):
    try:
        solicitar_redefinicao(email, users, enviar, environ)
    except Exception as exc:  # noqa: BLE001 - ninguém recebe o erro; registrado sem dados sensíveis
        logger.error("Falha ao processar a redefinição de senha (%s).", type(exc).__name__)
    finally:
        _vagas.release()


def agendar_redefinicao(email, users, enviar, environ=None):
    """solicitar_redefinicao fora da requisição. Devolve sempre a resposta genérica, sem consultar a conta;
    com a fila cheia, o pedido é descartado (só o log indica)."""
    if not _vagas.acquire(blocking=False):
        logger.warning("Redefinição de senha descartada: fila cheia.")
        return {"msg": MENSAGEM_GENERICA}
    try:
        _executor.submit(_redefinir_em_segundo_plano, email, users, enviar, environ)
    except RuntimeError:  # processo em encerramento
        _vagas.release()
        logger.warning("Redefinição de senha descartada: servidor em encerramento.")
    return {"msg": MENSAGEM_GENERICA}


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
    filtro = {"_id": oid, CAMPO_JTI: _hash_jti(jti), **FILTRO_PODE_REDEFINIR}
    if users.find_one(filtro, {"_id": 1}) is None:
        raise TokenRedefinicaoInvalido()
    nova_senha_hash = gerar_hash(nova_senha)
    atualizado = users.find_one_and_update(
        filtro,
        {"$set": {"senha": nova_senha_hash}, "$unset": {CAMPO_JTI: ""}},
    )
    if atualizado is None:
        raise TokenRedefinicaoInvalido()
