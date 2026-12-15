from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

#rotas
from app.db.mongo_connection import db
from app.utils.jwt_handler import create_access_token
from app.utils.password_reset import MENSAGEM_GENERICA, SenhasDivergentes, TokenRedefinicaoInvalido, redefinir_senha, solicitar_redefinicao
from app.utils.jwt_config import get_jwt_settings
from app.utils.rate_limit import COLECAO_LIMITES, criar_protecao
from app.utils.email_service import send_reset_email
from app.utils.login_google import ErroLoginGoogle, resolver_usuario_google
from app.schemas.client_schema import ForgotPasswordRequest, ResetPasswordRequest
from passlib.context import CryptContext
from google.oauth2 import id_token
from google.auth.transport import requests
from app.schemas.client_schema import GoogleLoginRequest, ClientLogin

router = APIRouter(prefix="/auth", tags=["Auth"])

users_collection = db["clientes"]
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto") 
# M-08: limitação de taxa (contadores em coleção dedicada; configuração inválida impede a inicialização).
protecao = criar_protecao(db[COLECAO_LIMITES], get_jwt_settings().secret_key)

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

    if not pwd_context.verify(dados.senha, user["senha"]):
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

    try:
        idinfo = id_token.verify_oauth2_token(
            dados.token,
            requests.Request(),
            "1063455431163-dfm6gi79r4gkiio0257iuh043tr3ocu3.apps.googleusercontent.com"
        )

        # A-02: email_verified, normalização e associação preservada.
        try:
            user = resolver_usuario_google(idinfo, users_collection)
        except ErroLoginGoogle as erro:
            raise HTTPException(status_code=erro.status_code, detail=erro.detail) from None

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
                "role": user.get("role", "cliente")
            }
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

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