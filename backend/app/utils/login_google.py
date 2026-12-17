"""Login com Google: verificação do ID token e resolução do usuário (A-02, Google Identity).

Configuração (D-G4): ``GOOGLE_CLIENT_ID`` é a única fonte da audiência esperada, sem valor
fixo de reserva. Ausente: login com Google desabilitado (503 genérico). Presente e inválida:
a importação das rotas falha e a aplicação não inicia.

Verificação (``verificar_token_google``): a assinatura, a audiência, o emissor e a validade
continuam a cargo do google-auth (``id_token.verify_oauth2_token``). A busca dos certificados
usa prazo explícito de rede. Token inválido -> 401; falha de transporte -> 503. Nenhuma
mensagem de exceção é devolvida ou registrada (apenas o tipo).

Resolução (``resolver_usuario_google``), identidade estável pelo ``sub``:

- exige ``email_verified is True`` e ``sub`` estritamente válido (sem normalização);
- valida e normaliza o e-mail recebido (A-02);
- procura primeiro por ``google_sub``; encontrada uma única conta, autentica-a sem alterar
  o e-mail armazenado (mesmo que o e-mail do Google tenha mudado);
- sem conta vinculada, qualquer conta com o mesmo e-mail resulta em conflito genérico (409):
  conta convencional (D-G1), conta Google legada sem ``google_sub`` (D-G2), conta com outro
  ``google_sub`` ou conta privilegiada. Nenhum documento existente é alterado;
- sem conta alguma, cria um cliente com ``google_sub`` persistido;
- ``DuplicateKeyError`` na criação: só devolve a conta se a releitura confirmar de novo a
  identidade (``google_sub`` igual, conta única); caso contrário, 409;
- mais de uma conta com o mesmo ``google_sub`` (ambiguidade) -> 409, sem JWT;
- falha do MongoDB -> 503 genérico.

Contas de administrador e barbeiro só entram com ``google_sub`` previamente vinculado;
nenhuma rota cria esse vínculo. A unicidade sob concorrência depende dos índices únicos de
``clientes.email`` e ``clientes.google_sub`` aplicados no banco (requisito de implantação).

Nenhuma mensagem ou log contém token, e-mail, ``sub`` ou texto de exceção.
"""

import logging
import re
from contextlib import closing
from itertools import islice

from google.auth import exceptions as google_exceptions
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.utils.email_normalizacao import EmailInvalido, validar_e_normalizar

logger = logging.getLogger(__name__)

MSG_FALHA_AUTENTICACAO = "Não foi possível autenticar com o Google."
MSG_EMAIL_NAO_VERIFICADO = MSG_FALHA_AUTENTICACAO
MSG_CONFLITO = "Não foi possível concluir o login. Tente novamente."
MSG_INDISPONIVEL = "Login com Google indisponível no momento. Tente novamente mais tarde."
MARCA_MIGRACAO = "email_normalizado_a02"
PERFIS_PRIVILEGIADOS = ("admin", "barbeiro")

VARIAVEL_CLIENT_ID = "GOOGLE_CLIENT_ID"
_PADRAO_CLIENT_ID = re.compile(r"[0-9]{1,32}-[0-9a-z]{1,64}\.apps\.googleusercontent\.com", re.ASCII)
SUB_TAMANHO_MAXIMO = 255
TOKEN_TAMANHO_MAXIMO = 8192
PRAZO_REDE_SEGUNDOS = 5


class ErroLoginGoogle(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class ConfiguracaoGoogleInvalida(RuntimeError):
    """GOOGLE_CLIENT_ID definida com valor inválido (a mensagem não contém o valor)."""


# ------------------------------------------------------------------ configuração (D-G4)
def carregar_client_id_google(environ):
    """Client ID esperado, ou None (login com Google desabilitado) se a variável não existir."""
    valor = environ.get(VARIAVEL_CLIENT_ID)
    if valor is None:
        return None
    if not isinstance(valor, str) or not _PADRAO_CLIENT_ID.fullmatch(valor):
        raise ConfiguracaoGoogleInvalida(
            f"{VARIAVEL_CLIENT_ID} inválida: esperado um Client ID OAuth do Google "
            "(<número>-<identificador>.apps.googleusercontent.com), sem espaços."
        )
    return valor


# ------------------------------------------------------------------ verificação do token
def sub_valido(sub):
    """String não vazia, ASCII imprimível sem espaços nem controles, até 255 caracteres."""
    return (
        type(sub) is str
        and 0 < len(sub) <= SUB_TAMANHO_MAXIMO
        and all(33 <= ord(c) <= 126 for c in sub)
    )


def _com_prazo(base):
    def requisitar(url, method="GET", body=None, headers=None, timeout=None, **kwargs):
        return base(url, method=method, body=body, headers=headers,
                    timeout=PRAZO_REDE_SEGUNDOS, **kwargs)
    return requisitar


def verificar_token_google(token, client_id, verificar=None, transporte=None):
    """Verifica o ID token (síncrono: executar fora do event loop). Devolve o ``idinfo``."""
    if type(token) is not str or not token or len(token) > TOKEN_TAMANHO_MAXIMO:
        raise ErroLoginGoogle(401, MSG_FALHA_AUTENTICACAO)
    if verificar is None:
        verificar = id_token.verify_oauth2_token
    proprio = transporte is None
    base = google_requests.Request() if proprio else transporte
    try:
        idinfo = verificar(token, _com_prazo(base), client_id)
    except google_exceptions.TransportError as erro:
        logger.warning("Login Google: falha ao obter os certificados (%s).", type(erro).__name__)
        raise ErroLoginGoogle(503, MSG_INDISPONIVEL) from None
    except (ValueError, google_exceptions.GoogleAuthError):
        raise ErroLoginGoogle(401, MSG_FALHA_AUTENTICACAO) from None
    finally:
        if proprio:
            base.session.close()
    if not isinstance(idinfo, dict):
        raise ErroLoginGoogle(401, MSG_FALHA_AUTENTICACAO)
    return idinfo


# ------------------------------------------------------------------ resolução do usuário
def _conta_por_sub(users, sub):
    """Conta vinculada ao ``sub``: None, a conta (única) ou 409 se ambígua/instável."""
    with closing(users.find({"google_sub": sub}, {"_id": 1})) as cursor:
        ids = [d["_id"] for d in islice(cursor, 2)]
    if not ids:
        return None
    if len(ids) > 1:
        logger.warning("Login Google: identidade vinculada a mais de uma conta.")
        raise ErroLoginGoogle(409, MSG_CONFLITO)
    conta = users.find_one({"_id": ids[0], "google_sub": sub})
    if conta is None or conta.get("google_sub") != sub:
        raise ErroLoginGoogle(409, MSG_CONFLITO)
    return conta


def _resolver(sub, email, nome, users):
    conta = _conta_por_sub(users, sub)
    if conta is not None:
        return conta

    if users.find_one({"email": email}, {"_id": 1}) is not None:
        # Conta convencional, legada sem google_sub, com outro sub ou privilegiada: sem associação.
        raise ErroLoginGoogle(409, MSG_CONFLITO)

    novo_usuario = {
        "email": email,
        "usuario": nome,
        "role": "cliente",
        "google_auth": True,
        "google_sub": sub,
    }
    try:
        resultado = users.insert_one(novo_usuario)
    except DuplicateKeyError:
        logger.warning("Login Google: conflito concorrente na criação automática.")
        conta = _conta_por_sub(users, sub)   # releitura: só a mesma identidade, confirmada de novo
        if conta is None:
            raise ErroLoginGoogle(409, MSG_CONFLITO) from None
        return conta

    conta = users.find_one({"_id": resultado.inserted_id})
    if conta is None or conta.get("google_sub") != sub:
        raise ErroLoginGoogle(409, MSG_CONFLITO)
    return conta


def resolver_usuario_google(idinfo, users):
    """Síncrono (PyMongo): executar fora do event loop."""
    if not isinstance(idinfo, dict) or idinfo.get("email_verified") is not True:
        raise ErroLoginGoogle(400, MSG_EMAIL_NAO_VERIFICADO)

    sub = idinfo.get("sub")
    if not sub_valido(sub):
        raise ErroLoginGoogle(400, MSG_FALHA_AUTENTICACAO)

    try:
        email = validar_e_normalizar(idinfo.get("email"))
    except EmailInvalido:
        raise ErroLoginGoogle(400, MSG_EMAIL_NAO_VERIFICADO) from None

    try:
        return _resolver(sub, email, idinfo.get("name", email), users)
    except ErroLoginGoogle:
        raise
    except PyMongoError as erro:
        logger.error("Login Google: banco de dados indisponível (%s).", type(erro).__name__)
        raise ErroLoginGoogle(503, MSG_INDISPONIVEL) from None
