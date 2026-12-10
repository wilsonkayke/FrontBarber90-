from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

#rotas
from app.db.mongo_connection import db
from app.utils.jwt_handler import create_access_token
from app.utils.password_reset import SenhasDivergentes, TokenRedefinicaoInvalido, redefinir_senha, solicitar_redefinicao
from app.utils.email_service import send_reset_email
from app.schemas.client_schema import ForgotPasswordRequest, ResetPasswordRequest
from passlib.context import CryptContext
from google.oauth2 import id_token
from google.auth.transport import requests
from app.schemas.client_schema import GoogleLoginRequest, ClientLogin

router = APIRouter(prefix="/auth", tags=["Auth"])

users_collection = db["clientes"]
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto") 

@router.post("/login")
async def login(dados: ClientLogin):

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
async def google_login(dados: GoogleLoginRequest):

    try:
        idinfo = id_token.verify_oauth2_token(
            dados.token,
            requests.Request(),
            "1063455431163-dfm6gi79r4gkiio0257iuh043tr3ocu3.apps.googleusercontent.com"
        )

        email = idinfo["email"]

        user = users_collection.find_one({"email": email})

        # cria usuário automaticamente
        if not user:

            novo_usuario = {
                "email": email,
                "usuario": idinfo.get("name", email),
                "role": "cliente",
                "google_auth": True
            }

            resultado = users_collection.insert_one(novo_usuario)

            user = users_collection.find_one({
                "_id": resultado.inserted_id
            })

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

    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/forgot-password")
async def forgot_password(dados: ForgotPasswordRequest):
    # A-01: resposta genérica; token nunca registrado em log nem devolvido.
    return solicitar_redefinicao(dados.email, users_collection, send_reset_email)


@router.post("/reset-password")
def reset_password(dados: ResetPasswordRequest):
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