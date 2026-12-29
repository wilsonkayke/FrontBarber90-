import logging
import os

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

#rotas
from app.db.mongo_connection import db
from app.utils.jwt_handler import create_access_token
from app.utils.password_reset import MENSAGEM_GENERICA, SenhasDivergentes, TokenRedefinicaoInvalido, redefinir_senha
# OB-15: a rota usa a versão que só agenda; consulta, gravação e envio ocorrem fora da requisição.
from app.utils.password_reset import agendar_redefinicao as solicitar_redefinicao
from app.utils.jwt_config import get_jwt_settings
from app.utils.rate_limit import COLECAO_LIMITES, criar_protecao
from app.utils.email_service import send_reset_email
from app.utils.login_google import (
    MSG_INDISPONIVEL as MSG_GOOGLE_INDISPONIVEL,
    ErroLoginGoogle,
    carregar_client_id_google,
    resolver_usuario_google,
    verificar_token_google,
)
from app.schemas.client_schema import ForgotPasswordRequest, ResetPasswordRequest
from passlib.context import CryptContext
from app.schemas.client_schema import GoogleLoginRequest, ClientLogin

router = APIRouter(prefix="/auth", tags=["Auth"])

users_collection = db["clientes"]
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto") 
# M-08: limitação de taxa (contadores em coleção dedicada; configuração inválida impede a inicialização).
protecao = criar_protecao(db[COLECAO_LIMITES], get_jwt_settings().secret_key)
# Google Identity (D-G4): audiência esperada só de GOOGLE_CLIENT_ID; valor inválido impede a inicialização.
GOOGLE_CLIENT_ID = carregar_client_id_google(os.environ)
MSG_FALHA_INTERNA = "Não foi possível concluir o login. Tente novamente mais tarde."
logger = logging.getLogger(__name__)
if GOOGLE_CLIENT_ID is None:
    logger.warning("Login com Google desabilitado: GOOGLE_CLIENT_ID não definida.")

@router.post("/login")
async def login(dados: ClientLogin, request: Request):

    # M-08: tentativa contada antes da consulta e do bcrypt (IP, depois par IP+e-mail).
    await protecao.login(request, dados.email)

    email = dados.email.strip().lower()

    user = users_collection.find_one({"email": email})

    if not user:
        raise HTTPException(
            status_code=400,
            detail="Email ou senha inválidos"
        )

    # Google Identity (G-05): conta sem credencial de senha válida -> mesma resposta genérica.
    senha_hash = user.get("senha")
    try:
        senha_confere = isinstance(senha_hash, str) and bool(senha_hash) and pwd_context.verify(dados.senha, senha_hash)
    except ValueError:
        logger.warning("Login: credencial de senha armazenada em formato não reconhecido.")
        senha_confere = False
    if not senha_confere:
        raise HTTPException(
            status_code=400,
            detail="Email ou senha inválidos"
        )

    access_token = create_access_token(
        data={
            "id": str(user["_id"]),
            "email": user["email"],
            "usuario": user.get("usuario", user["email"]),
            "role": user.get("role", "cliente")
        }
    )

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": str(user["_id"]),
            "email": user["email"],
            "usuario": user.get("usuario", user["email"]),
            "role": user.get("role", "cliente")
        }
    }

@router.post("/google")
async def google_login(dados: GoogleLoginRequest, request: Request):

    # M-08: tentativa contada antes da verificação do token.
    await protecao.google(request)

    if GOOGLE_CLIENT_ID is None:
        raise HTTPException(status_code=503, detail=MSG_GOOGLE_INDISPONIVEL)

    try:
        # Google Identity: verificação (rede com prazo) e resolução por sub (MongoDB) fora do event loop.
        idinfo = await run_in_threadpool(verificar_token_google, dados.token, GOOGLE_CLIENT_ID)
        user = await run_in_threadpool(lambda: resolver_usuario_google(idinfo, users_collection))

        access_token = create_access_token(
            data={
                "id": str(user["_id"]),
                "email": user["email"],
                "role": user.get("role", "cliente")
            }
        )

        return {
            "access_token": access_token,
            "token_type": "bearer",
            "user": {
                "id": str(user["_id"]),
                "email": user["email"],
                "usuario": user.get("usuario") or user["email"],
                "role": user.get("role", "cliente")
            }
        }

    except ErroLoginGoogle as erro:
        raise HTTPException(status_code=erro.status_code, detail=erro.detail) from None
    except HTTPException:
        raise
    except Exception as erro:
        # Sem str(e): só o tipo é registrado; não é tratado como credencial inválida.
        logger.error("Login Google: falha inesperada (%s).", type(erro).__name__)
        raise HTTPException(status_code=500, detail=MSG_FALHA_INTERNA) from None

@router.post("/forgot-password")
async def forgot_password(dados: ForgotPasswordRequest, request: Request):
    # M-08: 429 pelo limite de IP; esgotado o limite do e-mail, mesma resposta genérica e nenhum envio.
    if not await protecao.recuperacao(request, dados.email):
        return {"msg": MENSAGEM_GENERICA}
    # A-01: resposta genérica; token nunca registrado em log nem devolvido.
    return solicitar_redefinicao(dados.email, users_collection, send_reset_email)


@router.post("/reset-password")
def reset_password(dados: ResetPasswordRequest, request: Request):
    # M-08: tentativa contada antes da verificação do token e do bcrypt.
    protecao.redefinicao(request)
    try:
        redefinir_senha(dados.token, dados.nova_senha, dados.confirmar_senha, users_collection, pwd_context.hash)
    except SenhasDivergentes:
        raise HTTPException(
            status_code=400,
            detail="As senhas não coincidem"
        )
    except TokenRedefinicaoInvalido:
        raise HTTPException(
            status_code=401,
            detail="Token inválido ou expirado"
        )

    return {
        "msg": "Senha alterada com sucesso!"
    }