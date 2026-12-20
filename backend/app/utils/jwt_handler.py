import jwt
from jwt import PyJWTError
from datetime import datetime, timedelta

from app.utils.jwt_config import ALGORITHM, get_jwt_settings


def create_access_token(data: dict):
    settings = get_jwt_settings()
    to_encode = data.copy()

    expire = datetime.utcnow() + timedelta(minutes=settings.access_token_expire_minutes)
    to_encode.update({"exp": expire}) 

    encoded_jwt = jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)

    return encoded_jwt


def verify_token(token: str):
    settings = get_jwt_settings()
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        return payload
    except PyJWTError:
        return None 
    
#Reset token functions (Alterar senha) 
def create_reset_token(user_id, jti=None):
    settings = get_jwt_settings()
    payload = {
        "user_id": user_id,
        "type": "password_resert",
        "exp": datetime.utcnow() + timedelta(minutes=15)
    }
    if jti is not None:
        payload["jti"] = jti

    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)

def verify_reset_token(token):
    settings = get_jwt_settings()
    try:
       payload = jwt.decode(
           token,
           settings.secret_key,
           algorithms=[settings.algorithm]
       )

       if payload.get("type") != "password_resert":
           return None 
       
       return payload.get("user_id")
    
    except PyJWTError:
        return None


def verify_reset_claims(token):
    """A-01: (user_id, jti) de um token de redefinição válido, não expirado e com jti; senão None."""
    settings = get_jwt_settings()
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    except PyJWTError:
        return None
    user_id, jti = payload.get("user_id"), payload.get("jti")
    if payload.get("type") != "password_resert" or not isinstance(user_id, str) or not isinstance(jti, str) or not jti:
        return None
    return user_id, jti
