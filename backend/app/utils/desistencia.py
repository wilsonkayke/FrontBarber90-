"""Desistência transacional (C-01, RM-F4-07).

Leitura do agendamento, registro em `desistencias` e remoção do agendamento ocorrem
na mesma sessão e transação. A remoção é condicionada a `_id`, `cliente_id` e
`status: "agendado"`, e exige `deleted_count == 1`; qualquer falha ou conflito
aborta a transação inteira.

Resultados:
- sucesso: devolve o agendamento removido (o chamador notifica somente depois);
- SemAgendamentoElegivel (404): nenhum agendamento `agendado` do cliente;
- ConflitoDesistencia (409): conflito concorrente (ex.: chamada do barbeiro);
  a transação foi abortada e nada foi gravado;
- ResultadoDesistenciaIncerto (500): o resultado do commit é desconhecido; não se
  presume rollback nem sucesso, e nenhuma notificação deve ser enviada;
- FalhaDesistencia (500): falha definitiva antes do commit; nada foi gravado.

RN-DES-06 permanece parcialmente atendida: quando a desistência vence a corrida,
a chamada concorrente responde 409 (chamar_proximo_barbeiro não foi alterado).

Os logs registram apenas a classe e o código do erro do MongoDB, sem mensagens,
documentos, identificadores ou dados pessoais. Os objetos de acesso ao banco são
recebidos por parâmetro (sem conexão na importação).
"""
import logging
from datetime import datetime, timezone

from pymongo.errors import PyMongoError

logger = logging.getLogger(__name__)

ROTULO_TRANSITORIO = "TransientTransactionError"
ROTULO_COMMIT_INCERTO = "UnknownTransactionCommitResult"


class ErroDesistencia(Exception):
    status_code = 500
    detail = "Erro ao processar a desistência."

    def __init__(self):
        super().__init__(self.detail)


class SemAgendamentoElegivel(ErroDesistencia):
    status_code = 404
    detail = "Nenhum agendamento ativo encontrado."


class ConflitoDesistencia(ErroDesistencia):
    status_code = 409
    detail = "O agendamento foi alterado por outra operação. Atualize a página."


class ResultadoDesistenciaIncerto(ErroDesistencia):
    status_code = 500
    detail = (
        "Não foi possível confirmar o resultado da desistência. "
        "Atualize a página antes de tentar novamente."
    )


class FalhaDesistencia(ErroDesistencia):
    status_code = 500
    detail = "Erro ao processar a desistência."


def resumo_erro(erro):
    """Descrição segura de um erro do MongoDB: classe e código, sem mensagem."""
    return f"{type(erro).__name__} código={getattr(erro, 'code', None)}"


def classificar_erro_transacao(erro, fase_commit):
    """Classifica um erro do PyMongo ocorrido numa transação.

    Devolve "incerto" quando o resultado do commit é desconhecido (rótulo
    UnknownTransactionCommitResult ou erro no commit sem rótulo transitório),
    "conflito" para falhas transitórias com abort definitivo e "falha" para as demais.
    """
    if erro.has_error_label(ROTULO_COMMIT_INCERTO):
        return "incerto"
    if erro.has_error_label(ROTULO_TRANSITORIO):
        return "conflito"
    if fase_commit:
        return "incerto"
    return "falha"


def montar_documento_desistencia(agendamento, cliente_id, usuario, agora):
    entrada_em = agendamento.get("entrada_em")
    if entrada_em:
        tempo_espera = int(
            (agora - entrada_em.astimezone(timezone.utc)).total_seconds() / 60
        )
    else:
        tempo_espera = 0

    return {
        "id_agendamento": agendamento["_id"],
        "id_cliente": cliente_id,
        "barber_id": agendamento.get("barber_id"),
        "servico_id": agendamento.get("servico_id"),
        "email": usuario.get("email"),
        "role": usuario.get("role"),
        "data_agendamento": agendamento.get("horario"),
        "data_entrada_fila": entrada_em,
        "data_desistencia": agora,
        "tempo_espera_minutos": max(0, tempo_espera),
        "status_anterior": "agendado",
        "motivo": "cliente_desistiu_via_site",
    }


def registrar_desistencia(client, agendamentos, desistencias, cliente_id, usuario, agora=None):
    """Executa a desistência numa transação e devolve o agendamento removido."""
    agora = agora or datetime.now(timezone.utc)
    fase_commit = False
    agendamento = None

    try:
        with client.start_session() as session:
            with session.start_transaction():
                agendamento = agendamentos.find_one(
                    {"cliente_id": cliente_id, "status": "agendado"},
                    session=session,
                )
                if not agendamento:
                    raise SemAgendamentoElegivel()

                desistencias.insert_one(
                    montar_documento_desistencia(agendamento, cliente_id, usuario, agora),
                    session=session,
                )

                remocao = agendamentos.delete_one(
                    {
                        "_id": agendamento["_id"],
                        "cliente_id": cliente_id,
                        "status": "agendado",
                    },
                    session=session,
                )
                if remocao.deleted_count != 1:
                    raise ConflitoDesistencia()

                # A saída do bloco confirma a transação (commit).
                fase_commit = True

    except ErroDesistencia:
        raise

    except PyMongoError as erro:
        tipo = classificar_erro_transacao(erro, fase_commit)
        if tipo == "conflito":
            logger.warning("Desistência abortada por conflito transacional (%s)", resumo_erro(erro))
            raise ConflitoDesistencia() from None
        if tipo == "incerto":
            logger.error("Desistência com resultado de commit desconhecido (%s)", resumo_erro(erro))
            raise ResultadoDesistenciaIncerto() from None
        logger.error("Desistência abortada por falha no MongoDB (%s)", resumo_erro(erro))
        raise FalhaDesistencia() from None

    return agendamento
