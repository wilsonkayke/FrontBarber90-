from jose import JWTError, jwt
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
    except JWTError:
        return None 
    
#Reset token functions (Alterar senha) 
def create_reset_token(user_id):
    settings = get_jwt_settings()
    payload = {
        "user_id": user_id,
        "type": "password_resert",
        "exp": datetime.utcnow() + timedelta(minutes=15)
    }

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
    
    except JWTError:
        return None
