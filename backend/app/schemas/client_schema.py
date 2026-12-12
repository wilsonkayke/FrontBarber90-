from pydantic import BaseModel, EmailStr, validator
from datetime import datetime
from typing import Optional

from app.utils.email_normalizacao import validar_e_normalizar

class ClientBase(BaseModel):
    usuario: str
    email: EmailStr

    @validator("email")
    def normalizar(cls, v):
        # A-02: depois da validação do EmailStr.
        return validar_e_normalizar(v)

class ClientCreate(ClientBase):
    senha: str
    confirmar_senha: str

    @validator("confirmar_senha")
    def senhas_iguais(cls, v, values):
        if "senha" in values and v != values["senha"]:
            raise ValueError("As senhas não coincidem")
        return v

class ClientLogin(BaseModel):
    email: EmailStr
    senha: str

    @validator("email")
    def normalizar(cls, v):
        # A-02: depois da validação do EmailStr.
        return validar_e_normalizar(v)

class ClientResponse(BaseModel):
    id: str
    usuario: str
    email: EmailStr
    created_at: datetime

class GoogleLoginRequest(BaseModel):
    token: str

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

    @validator("email")
    def normalizar(cls, v):
        # A-02: depois da validação do EmailStr.
        return validar_e_normalizar(v)

class ResetPasswordRequest(BaseModel):  
    token: str
    nova_senha: str
    confirmar_senha: str 

    @validator("confirmar_senha")
    def senhas_iguais(cls, v, values):
        if "nova_senha" in values and v != values["nova_senha"]:
            raise ValueError("As senhas não coincidem")
        return v    