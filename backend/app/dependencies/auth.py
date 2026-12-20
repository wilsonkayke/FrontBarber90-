from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import jwt
from jwt import ExpiredSignatureError, PyJWTError

# 🔐 Config (centralizada em app.utils.jwt_config)
from app.utils.jwt_config import ALGORITHM, get_jwt_settings

security = HTTPBearer()


# 🔎 Verifica token
def verify_token(token: str):
    settings = get_jwt_settings()
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        if payload.get("type") is not None:   # A-01: token de redefinição (ou outra finalidade) não autentica
            return None
        return payload
    except ExpiredSignatureError:
        return "expired"
    except PyJWTError:
        return None


# 👤 Usuário autenticado
def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security)
):
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token não fornecido"
        )

    token = credentials.credentials
    payload = verify_token(token)

    if payload == "expired":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expirado"
        )

    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido"
        )

    return payload


# 🔐 Apenas admin
def get_admin(user: dict = Depends(get_current_user)): 
    role = str(user.get("role", "")).strip().lower()

    if role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso permitido apenas para administradores"
        )

    return user 

def get_barbeiro(user: dict = Depends(get_current_user)):
    role = str(user.get("role", "")).strip().lower()
    
    if role != "barbeiro":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso permitido apenas para barbeiros"
        )
    return user