from passlib.context import CryptContext
from app.db.mongo_connection import db
from app.utils.security import hash_password
from app.utils.email_normalizacao import EmailInvalido, validar_e_normalizar
from pymongo.errors import DuplicateKeyError


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

usuarios = db["clientes"]  # ou "usuarios" se você usa essa coleção

def criar_admin():

    email = ""
    senha = ""

    # A-02: forma canônica antes da consulta e da gravação.
    try:
        email = validar_e_normalizar(email)
    except EmailInvalido:
        print("E-mail inválido.")
        return

    # Verifica se já existe
    if usuarios.find_one({"email": email}):
        print("Admin já existe")
        return

    senha_hash = pwd_context.hash(senha)

    admin = {
        "usuario": "Administrador",
        "email": email,
        "senha": senha_hash,
        "role": "admin",
        "status": "ativo"
    }

    try:
        usuarios.insert_one(admin)
    except DuplicateKeyError:
        print("Admin já existe")
        return

    print("Admin criado com sucesso!")

if __name__ == "__main__":
    criar_admin()