"""Criação transacional de agendamento (A-04, RM-F4-04; unicidade da A-03).

As verificações de agendamento ativo do cliente (RN-AGD-11) e de horário reservado
(RN-AGD-12) ocorrem dentro da mesma transação da inserção. A garantia sob
concorrência vem dos índices únicos parciais definidos em
`scripts/indices_integridade.py`; sem eles, as verificações reduzem mas não
eliminam a corrida. `DuplicateKeyError` é classificado pelo índice efetivamente
violado; índices desconhecidos recebem mensagem genérica.

Os objetos de acesso ao banco são recebidos por parâmetro (sem conexão na
importação). Os logs registram apenas classe e código do erro.
"""
import logging
import re

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.utils.desistencia import classificar_erro_transacao, resumo_erro

logger = logging.getLogger(__name__)

# Definição de agendamento ativo (RN-AGD-01). Os estados legados `na_fila` e
# `aguardando` continuam pendentes (RM-F4-03) e não são tratados aqui.
STATUS_ATIVOS = ("agendado", "chamado", "em_atendimento")

INDICE_CLIENTE_ATIVO = "uniq_agendamento_ativo_por_cliente"
INDICE_HORARIO_BARBEIRO = "uniq_horario_agendado_por_barbeiro"

MSG_CLIENTE_ATIVO = "Você já possui um agendamento ativo."
MSG_HORARIO_RESERVADO = "Horário já reservado"
MSG_DUPLICIDADE_GENERICA = "Não foi possível realizar o agendamento por conflito de dados."
MSG_CONFLITO = "Conflito ao realizar agendamento. Tente novamente."
MSG_RESULTADO_INCERTO = (
    "Não foi possível confirmar o agendamento. "
    "Verifique seus agendamentos antes de tentar novamente."
)
MSG_FALHA = "Erro ao realizar agendamento."

_PADRAO_INDICE = re.compile(r"index: (\S+) dup key")


class ErroCriacaoAgendamento(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def indice_violado(erro):
    """Identifica o índice violado por um DuplicateKeyError.

    Devolve INDICE_CLIENTE_ATIVO, INDICE_HORARIO_BARBEIRO ou None (desconhecido).
    Usa `keyPattern` (servidor 4.4+) e, na falta dele, o nome do índice na mensagem.
    """
    detalhes = getattr(erro, "details", None) or {}
    chaves = detalhes.get("keyPattern")
    if isinstance(chaves, dict) and chaves:
        campos = tuple(chaves)
        if campos == ("cliente_id",):
            return INDICE_CLIENTE_ATIVO
        if campos == ("barber_id", "horario"):
            return INDICE_HORARIO_BARBEIRO
        return None

    achado = _PADRAO_INDICE.search(str(detalhes.get("errmsg", "")))
    nome = achado.group(1) if achado else None
    if nome in (INDICE_CLIENTE_ATIVO, INDICE_HORARIO_BARBEIRO):
        return nome
    return None


def mensagem_duplicidade(erro):
    indice = indice_violado(erro)
    if indice == INDICE_CLIENTE_ATIVO:
        return MSG_CLIENTE_ATIVO
    if indice == INDICE_HORARIO_BARBEIRO:
        return MSG_HORARIO_RESERVADO
    return MSG_DUPLICIDADE_GENERICA


def criar_agendamento_transacional(client, agendamentos, nao_comparecimentos, agendamento, agora):
    """Insere o agendamento e invalida notificações anteriores numa transação.

    Devolve o `_id` inserido; levanta ErroCriacaoAgendamento (409 ou 500).
    """
    cliente_id = agendamento["cliente_id"]
    fase_commit = False

    try:
        with client.start_session() as session:
            with session.start_transaction():
                ativo = agendamentos.find_one(
                    {"cliente_id": cliente_id, "status": {"$in": list(STATUS_ATIVOS)}},
                    {"_id": 1},
                    session=session,
                )
                if ativo:
                    raise ErroCriacaoAgendamento(409, MSG_CLIENTE_ATIVO)

                ocupado = agendamentos.find_one(
                    {
                        "barber_id": agendamento["barber_id"],
                        "horario": agendamento["horario"],
                        "status": "agendado",
                    },
                    {"_id": 1},
                    session=session,
                )
                if ocupado:
                    raise ErroCriacaoAgendamento(409, MSG_HORARIO_RESERVADO)

                resultado = agendamentos.insert_one(agendamento, session=session)

                # Invalida notificações anteriores de não comparecimento.
                nao_comparecimentos.update_many(
                    {
                        "cliente_id": cliente_id,
                        "status": "nao_compareceu",
                        "notificacao_visualizada": False,
                        "notificacao_invalidada": {"$ne": True},
                        "expirado_em": {"$lte": agendamento["created_at"]},
                    },
                    {
                        "$set": {
                            "notificacao_invalidada": True,
                            "notificacao_invalidada_em": agora,
                        }
                    },
                    session=session,
                )

                # A saída do bloco confirma a transação (commit).
                fase_commit = True

    except ErroCriacaoAgendamento:
        raise

    except DuplicateKeyError as erro:
        indice = indice_violado(erro) or "desconhecido"
        logger.warning("Criação de agendamento recusada por índice único (%s)", indice)
        raise ErroCriacaoAgendamento(409, mensagem_duplicidade(erro)) from None

    except PyMongoError as erro:
        tipo = classificar_erro_transacao(erro, fase_commit)
        if tipo == "conflito":
            logger.warning("Criação de agendamento abortada por conflito (%s)", resumo_erro(erro))
            raise ErroCriacaoAgendamento(409, MSG_CONFLITO) from None
        if tipo == "incerto":
            logger.error("Criação de agendamento com commit desconhecido (%s)", resumo_erro(erro))
            raise ErroCriacaoAgendamento(500, MSG_RESULTADO_INCERTO) from None
        logger.error("Criação de agendamento abortada por falha no MongoDB (%s)", resumo_erro(erro))
        raise ErroCriacaoAgendamento(500, MSG_FALHA) from None

    return resultado.inserted_id
