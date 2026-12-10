from fastapi import APIRouter, HTTPException, Depends, Request
from app.db.mongo_connection import db, client
from bson import ObjectId
from fastapi import APIRouter, HTTPException, Depends
from app.dependencies.auth import get_current_user, get_admin
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from app.services.notificacao_fila import obter_filtro_fila, notificar_atualizacao_fila
from app.utils.desistencia import ErroDesistencia, registrar_desistencia

import logging
from app.websocket.manager import manager

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/fila",
    tags=["Fila"]
)

agendamentos_collection = db["agendamentos"]
desistencias_collection = db["desistencias"]

@router.delete("/agendamentos/sair")
async def sair_fila(usuario=Depends(get_current_user)):

    cliente_id = ObjectId(usuario["id"])

    # Leitura, registro e remoção numa única transação (C-01).
    try:
        agendamento = registrar_desistencia(
            client,
            agendamentos_collection,
            desistencias_collection,
            cliente_id,
            usuario
        )
    except ErroDesistencia as erro:
        raise HTTPException(
            status_code=erro.status_code,
            detail=erro.detail
        ) from None

    # A transação já foi confirmada neste ponto.
    evento = {
        "tipo": "cliente_desistiu",
        "agendamento_id": str(agendamento["_id"]),
        "cliente_id": str(cliente_id),
        "barber_id": str(agendamento["barber_id"]),
        "status": "cancelado"
    }   

    try:
        await manager.enviar_para_barbeiro(
            str(agendamento["barber_id"]),
            evento
        )
    except Exception:
        logger.exception(
            "Erro ao notificar barbeiro sobre desistência"
        )

    try:
        await manager.enviar_para_admins(evento)
    except Exception:
        logger.exception(
            "Erro ao notificar administradores sobre desistência"
        )
        
    await notificar_atualizacao_fila(
        agendamento["barber_id"],
        agendamento["horario"]
    )

    return {
        "msg": "Você saiu da fila de espera com sucesso."
    }
    

# =========================================================
# 📌 Fila do usuário (posição real)
#           Rota fila
# =========================================================


@router.get("/")
async def minha_fila(usuario=Depends(get_current_user)):

    cliente_id = ObjectId(usuario["id"])

    agendamento = agendamentos_collection.find_one({
        "cliente_id": cliente_id,
        "status": "agendado"
    })

    if not agendamento:
        return {
            "posicao": None,
            "pessoas_a_frente": 0,
            "total_na_fila": 0
        }

    # Reutiliza a regra de negócio da fila
    filtro = obter_filtro_fila(
        agendamento["barber_id"],
        agendamento["horario"]
    )

    agendamentos = list(
        agendamentos_collection.find(filtro).sort([
            ("horario", 1),
            ("_id", 1)
        ])
    )

    total = len(agendamentos)
    posicao = None

    for index, ag in enumerate(agendamentos):
        if ag["_id"] == agendamento["_id"]:
            posicao = index + 1
            break

    return {
        "usuario_logado": usuario["id"],
        "posicao": posicao,
        "pessoas_a_frente": posicao - 1 if posicao else 0,
        "total_na_fila": total
    }   
