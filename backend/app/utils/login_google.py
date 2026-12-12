"""Resolução do usuário no login com Google (A-02).

Recebe o ``idinfo`` já verificado pelo google-auth e a coleção de usuários
(injetada, para testes sem banco). Regras:

- exige ``email_verified is True``;
- valida e normaliza o e-mail recebido;
- preserva a associação existente: uma conta sem ``google_auth`` só é usada
  quando o e-mail recebido (sem espaços) é idêntico ao armazenado, como antes;
  a coincidência obtida apenas pela normalização não autoriza a associação;
- conta convencional cujo e-mail foi alterado pela migração
  (``email_normalizado_a02``) não é associada automaticamente (B1);
- contas de barbeiro e administrador só entram pelo Google com identidade
  previamente vinculada (``google_sub`` igual ao ``sub`` verificado); nenhuma rota
  grava esse vínculo hoje, logo a entrada automática dessas contas fica bloqueada
  (pendência: associação segura por ``sub``). ``google_auth`` sozinho não basta;
- conflito concorrente na criação automática responde 409 genérico.

Nenhuma mensagem contém o e-mail, o token ou o texto da exceção do banco.
"""

import logging

from pymongo.errors import DuplicateKeyError

from app.utils.email_normalizacao import EmailInvalido, validar_e_normalizar

logger = logging.getLogger(__name__)

MSG_EMAIL_NAO_VERIFICADO = "Não foi possível autenticar com o Google."
MSG_CONFLITO = "Não foi possível concluir o login. Tente novamente."
MARCA_MIGRACAO = "email_normalizado_a02"
PERFIS_PRIVILEGIADOS = ("admin", "barbeiro")


class ErroLoginGoogle(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def resolver_usuario_google(idinfo, users):
    if not isinstance(idinfo, dict) or idinfo.get("email_verified") is not True:
        raise ErroLoginGoogle(400, MSG_EMAIL_NAO_VERIFICADO)

    bruto = idinfo.get("email")
    try:
        email = validar_e_normalizar(bruto)
    except EmailInvalido:
        raise ErroLoginGoogle(400, MSG_EMAIL_NAO_VERIFICADO) from None

    user = users.find_one({"email": email})

    if user is not None:
        perfil = str(user.get("role", "")).strip().lower()
        if perfil in PERFIS_PRIVILEGIADOS:
            sub = idinfo.get("sub")
            if not (isinstance(sub, str) and sub and user.get("google_sub") == sub):
                raise ErroLoginGoogle(409, MSG_CONFLITO)
            return user
        if not user.get("google_auth"):
            if user.get(MARCA_MIGRACAO) is True or bruto.strip() != user.get("email"):
                # Coincidência criada pela normalização: não amplia a associação.
                raise ErroLoginGoogle(409, MSG_CONFLITO)
        return user

    novo_usuario = {
        "email": email,
        "usuario": idinfo.get("name", email),
        "role": "cliente",
        "google_auth": True,
    }
    try:
        resultado = users.insert_one(novo_usuario)
    except DuplicateKeyError:
        logger.warning("Login Google: conflito concorrente na criação automática.")
        raise ErroLoginGoogle(409, MSG_CONFLITO) from None

    return users.find_one({"_id": resultado.inserted_id})
