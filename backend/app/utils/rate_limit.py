"""Limitação de taxa (rate limiting) das rotas de autenticação (M-08, RM-F6-08).

Arquitetura
-----------
- Janela fixa por política: a janela vigente é ``floor(agora / duracao)``. Cada contador é um
  documento da coleção dedicada ``limites_taxa`` com ``_id = "<política>:<hmac>:<janela>"``,
  ``n`` (tentativas na janela) e ``expira_em`` (fim da janela, UTC).
- Incremento atômico: ``find_one_and_update`` com ``$inc`` e ``upsert`` devolve o valor já
  incrementado. Cada requisição recebe um número de ordem distinto na janela e só é aceita se
  esse número for <= limite; requisições concorrentes não ultrapassam a capacidade da janela
  (garantia do servidor MongoDB para atualizações de um único documento; os testes locais só
  simulam essa propriedade).
- Mudança de janela: a nova janela é outro documento (outro ``_id``); nada depende do monitor
  TTL, que serve apenas para remover documentos vencidos (índice criado por
  ``scripts/indice_ttl_limites.py``, com autorização própria).
- Rajada na fronteira: como toda janela fixa, até ``2 x limite`` tentativas podem ocorrer num
  intervalo curto que atravesse o fim de uma janela e o início da seguinte.
- Contagem de TENTATIVAS (não de falhas), antes das operações custosas (bcrypt, verificação do
  token Google, envio de e-mail). Nenhum contador é apagado ou decrementado após sucesso.
- Vários limites por requisição são avaliados em ordem fixa (login: IP e depois par IP+e-mail;
  cadastro: hora e depois dia; recuperação: IP e depois e-mail); a primeira rejeição interrompe a avaliação: os contadores seguintes não são
  incrementados, e os anteriores mantêm a tentativa registrada (ela ocorreu). Na rejeição, os
  demais contadores aplicáveis são apenas lidos para que o Retry-After cubra todos os limites
  esgotados.
- Upserts concorrentes: o servidor (>= 4.2) repete sozinho o upsert por igualdade de ``_id``;
  se ainda assim ocorrer DuplicateKeyError, a operação é repetida uma vez (o documento já
  existe, então a repetição é um incremento comum). Persistindo, falha fechada (503).
- Privacidade: identidades (IP, e-mail normalizado) entram apenas como HMAC-SHA256 com chave
  derivada do SECRET_KEY validado (``jwt_config``) e separação de domínio por política e tipo.
  Nada é registrado em texto puro, nem nos documentos nem nos logs.
- Indisponibilidade do armazenamento (erro, prazo excedido): falha fechada, HTTP 503 genérico.
  As operações usam ``pymongo.timeout`` com prazo curto.
- Operações síncronas: em rotas ``async def`` o limitador roda em threadpool
  (``run_in_threadpool``), fora do event loop; em rotas ``def`` o FastAPI já executa a rota
  inteira em threadpool.

Identificação do IP
-------------------
Por padrão (sem configuração) usa-se somente o endereço da conexão (``request.client.host``)
e ``X-Forwarded-For`` é ignorado. Proxies confiáveis são configurados por
``RATE_LIMIT_PROXY_MODE``: ``none`` (padrão), ``hops`` (``RATE_LIMIT_PROXY_HOPS=N``: o N-ésimo
endereço a partir da direita, acrescentado pelo proxy) ou ``cidrs``
(``RATE_LIMIT_TRUSTED_PROXIES``: percorre da direita para a esquerda enquanto o endereço for
de proxy confiável). A topologia do Render NÃO está comprovada; a configuração de produção é
pendente. Interação com o Uvicorn: com ``--forwarded-allow-ips`` diferente do padrão o
Uvicorn reescreve ``request.client`` a partir do ``X-Forwarded-For`` (com ``*``, usa o
endereço mais à esquerda, controlado pelo cliente). Em produção, manter o padrão do Uvicorn
(127.0.0.1) ou ``--no-proxy-headers`` e configurar os proxies somente aqui.

Este módulo não acessa banco nem rede na importação.
"""

import hashlib
import hmac
import ipaddress
import logging
import math
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import pymongo
from fastapi import HTTPException
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from starlette.concurrency import run_in_threadpool

from app.utils.email_normalizacao import normalizar_email

logger = logging.getLogger(__name__)

COLECAO_LIMITES = "limites_taxa"
INDICE_TTL = "ttl_expira_em"
PRAZO_MONGO_SEGUNDOS = 2.0
MSG_LIMITE = "Muitas tentativas. Tente novamente mais tarde."
MSG_INDISPONIVEL = "Serviço temporariamente indisponível. Tente novamente mais tarde."
_ROTULO_CHAVE = b"BarberFlow/limites-taxa/chave/v1"
_SEM_ENDERECO = "sem-endereco"


@dataclass(frozen=True)
class Politica:
    nome: str
    limite: int
    janela_segundos: int


POLITICAS = {
    p.nome: p
    for p in (
        Politica("login_ip", 20, 15 * 60),
        Politica("login_par", 5, 15 * 60),
        Politica("google_ip", 20, 15 * 60),
        Politica("recuperacao_ip", 10, 60 * 60),
        Politica("recuperacao_email", 3, 60 * 60),
        Politica("redefinicao_ip", 10, 15 * 60),
        Politica("cadastro_ip_hora", 5, 60 * 60),
        Politica("cadastro_ip_dia", 20, 24 * 60 * 60),
    )
}


class LimiteExcedido(Exception):
    def __init__(self, politica, retry_after):
        super().__init__(politica)
        self.politica = politica
        self.retry_after = retry_after


class ArmazenamentoIndisponivel(Exception):
    """Falha ou prazo excedido no armazenamento dos contadores (sem detalhes)."""


class ConfiguracaoInvalida(ValueError):
    """Configuração de proxies ou de segredo inválida."""


# --------------------------------------------------------------------------- chaves (HMAC)

def derivar_chave(segredo):
    """Chave do limitador derivada do SECRET_KEY (não reutiliza a chave JWT diretamente)."""
    if not isinstance(segredo, str) or not segredo:
        raise ConfiguracaoInvalida("Segredo ausente.")
    return hmac.new(segredo.encode("utf-8"), _ROTULO_CHAVE, hashlib.sha256).digest()


def identificador(chave, politica, tipo, valor):
    """HMAC-SHA256 com separação de domínio (política e tipo da identidade)."""
    mensagem = "\x00".join(("v1", politica, tipo, valor)).encode("utf-8")
    return hmac.new(chave, mensagem, hashlib.sha256).hexdigest()


# --------------------------------------------------------------------------- endereço IP

def _interpretar_endereco(texto):
    """Endereço IP válido ou None. Aceita porta (``1.2.3.4:80``, ``[::1]:80``)."""
    if not isinstance(texto, str):
        return None
    valor = texto.strip().strip('"')
    if not valor or len(valor) > 64:
        return None
    if valor.startswith("["):
        fim = valor.find("]")
        if fim < 0:
            return None
        resto = valor[fim + 1:]
        if resto and not (resto.startswith(":") and resto[1:].isdigit()):
            return None
        valor = valor[1:fim]
    elif valor.count(":") == 1:
        host, porta = valor.split(":")
        if not porta.isdigit():
            return None
        valor = host
    if "%" in valor:
        return None
    try:
        endereco = ipaddress.ip_address(valor)
    except ValueError:
        return None
    if isinstance(endereco, ipaddress.IPv6Address) and endereco.ipv4_mapped is not None:
        return endereco.ipv4_mapped
    return endereco


def chave_endereco(endereco):
    """IPv4 completo; IPv6 agrupado por prefixo /64."""
    if endereco is None:
        return _SEM_ENDERECO
    if isinstance(endereco, ipaddress.IPv6Address):
        return str(ipaddress.IPv6Network((endereco, 64), strict=False))
    return str(endereco)


@dataclass(frozen=True)
class ConfigProxy:
    modo: str = "none"
    saltos: int = 0
    redes: tuple = ()

    @classmethod
    def do_ambiente(cls, environ=None):
        env = os.environ if environ is None else environ
        modo = (env.get("RATE_LIMIT_PROXY_MODE") or "none").strip().lower()
        if modo == "none":
            return cls()
        if modo == "hops":
            texto = (env.get("RATE_LIMIT_PROXY_HOPS") or "").strip()
            if not texto.isdigit() or not 1 <= int(texto) <= 5:
                raise ConfiguracaoInvalida("RATE_LIMIT_PROXY_HOPS deve ser um inteiro de 1 a 5.")
            return cls(modo="hops", saltos=int(texto))
        if modo == "cidrs":
            itens = [i.strip() for i in (env.get("RATE_LIMIT_TRUSTED_PROXIES") or "").split(",") if i.strip()]
            if not itens:
                raise ConfiguracaoInvalida("RATE_LIMIT_TRUSTED_PROXIES vazia.")
            try:
                redes = tuple(ipaddress.ip_network(i, strict=False) for i in itens)
            except ValueError:
                raise ConfiguracaoInvalida("RATE_LIMIT_TRUSTED_PROXIES inválida.") from None
            if any(r.prefixlen == 0 for r in redes):
                raise ConfiguracaoInvalida("RATE_LIMIT_TRUSTED_PROXIES não pode confiar em todos os endereços.")
            return cls(modo="cidrs", redes=redes)
        raise ConfiguracaoInvalida("RATE_LIMIT_PROXY_MODE inválido.")

    def confiavel(self, endereco):
        return endereco is not None and any(endereco in r for r in self.redes)


def _lista_encaminhada(valores):
    """Combina cabeçalhos X-Forwarded-For repetidos na ordem recebida (RFC 9110, 5.3)."""
    itens = []
    for valor in valores:
        itens.extend(parte.strip() for parte in valor.split(","))
    return itens


def resolver_ip(endereco_conexao, valores_xff, config):
    """Chave de rede do cliente. O cliente não escolhe a própria identidade:

    - ``none``: só o endereço da conexão.
    - ``hops``: o N-ésimo item a partir da direita (escrito pelo proxy mais próximo de nós);
      lista curta ou item inválido -> endereço da conexão.
    - ``cidrs``: se a conexão vem de proxy confiável, percorre da direita para a esquerda
      enquanto o item for proxy confiável; o primeiro item não confiável é o cliente; item
      inválido ou lista esgotada -> último endereço confiável visto (nunca um valor à esquerda).
    """
    conexao = _interpretar_endereco(endereco_conexao)
    if config.modo == "none":
        return chave_endereco(conexao)
    itens = _lista_encaminhada(valores_xff or [])
    if config.modo == "hops":
        if len(itens) < config.saltos:
            return chave_endereco(conexao)
        candidato = _interpretar_endereco(itens[-config.saltos])
        return chave_endereco(candidato if candidato is not None else conexao)
    # cidrs
    atual = conexao
    if not config.confiavel(atual):
        return chave_endereco(atual)
    for item in reversed(itens):
        candidato = _interpretar_endereco(item)
        if candidato is None:
            break
        atual = candidato
        if not config.confiavel(candidato):
            break
    return chave_endereco(atual)


def ip_da_requisicao(request, config):
    cliente = request.client
    host = cliente.host if cliente is not None else None
    return resolver_ip(host, request.headers.getlist("x-forwarded-for"), config)


# --------------------------------------------------------------------------- armazenamento

class ArmazenamentoMongo:
    """Contadores numa coleção MongoDB. Recebe a coleção (sem conexão na importação)."""

    def __init__(self, colecao, prazo=PRAZO_MONGO_SEGUNDOS, contexto_prazo=None):
        self._colecao = colecao
        self._prazo = prazo
        self._contexto_prazo = contexto_prazo or pymongo.timeout

    def incrementar(self, id_doc, expira_em):
        try:
            with self._contexto_prazo(self._prazo):
                return self._incrementar(id_doc, expira_em)
        except ArmazenamentoIndisponivel:
            raise
        except Exception as erro:  # noqa: BLE001 - falha fechada, sem detalhes
            logger.error("Limitador: falha no armazenamento (%s).", type(erro).__name__)
            raise ArmazenamentoIndisponivel() from None

    def _incrementar(self, id_doc, expira_em):
        for tentativa in range(2):
            try:
                doc = self._colecao.find_one_and_update(
                    {"_id": id_doc},
                    {"$inc": {"n": 1}, "$setOnInsert": {"expira_em": expira_em}},
                    upsert=True,
                    return_document=ReturnDocument.AFTER,
                    projection={"n": 1},
                )
            except DuplicateKeyError:
                if tentativa == 0:
                    continue
                raise
            n = doc.get("n") if isinstance(doc, dict) else None
            if type(n) is not int or n < 1:
                raise ArmazenamentoIndisponivel()
            return n
        raise ArmazenamentoIndisponivel()  # inalcançável

    def ler(self, id_doc):
        try:
            with self._contexto_prazo(self._prazo):
                doc = self._colecao.find_one({"_id": id_doc}, {"n": 1})
        except Exception as erro:  # noqa: BLE001
            logger.error("Limitador: falha no armazenamento (%s).", type(erro).__name__)
            raise ArmazenamentoIndisponivel() from None
        if doc is None:
            return 0
        n = doc.get("n")
        if type(n) is not int or n < 0:
            raise ArmazenamentoIndisponivel()
        return n


# --------------------------------------------------------------------------- limitador

class Limitador:
    def __init__(self, armazenamento, chave, relogio=time.time, executar_em_thread=run_in_threadpool):
        self._armazenamento = armazenamento
        self._chave = chave
        self._relogio = relogio
        self._executar_em_thread = executar_em_thread

    def _janela(self, politica, agora):
        indice = int(agora // politica.janela_segundos)
        fim = (indice + 1) * politica.janela_segundos
        return indice, fim

    def _id(self, politica, tipo, valor, indice):
        return f"{politica.nome}:{identificador(self._chave, politica.nome, tipo, valor)}:{indice}"

    def verificar(self, regras):
        """Avalia ``regras`` = [(Politica, tipo, valor), ...] em ordem. Lança LimiteExcedido
        (com o maior Retry-After entre os limites esgotados) ou ArmazenamentoIndisponivel."""
        agora = float(self._relogio())
        for posicao, (politica, tipo, valor) in enumerate(regras):
            indice, fim = self._janela(politica, agora)
            n = self._armazenamento.incrementar(
                self._id(politica, tipo, valor, indice),
                datetime.fromtimestamp(fim, tz=timezone.utc),
            )
            if n > politica.limite:
                retry = _segundos_ate(fim, agora)
                for outra, outro_tipo, outro_valor in regras[posicao + 1:]:
                    o_indice, o_fim = self._janela(outra, agora)
                    if self._armazenamento.ler(self._id(outra, outro_tipo, outro_valor, o_indice)) >= outra.limite:
                        retry = max(retry, _segundos_ate(o_fim, agora))
                raise LimiteExcedido(politica.nome, retry)

    async def verificar_async(self, regras):
        await self._executar_em_thread(self.verificar, regras)


def _segundos_ate(fim, agora):
    return max(1, int(math.ceil(fim - agora)))


def erro_http(erro):
    if isinstance(erro, LimiteExcedido):
        return HTTPException(status_code=429, detail=MSG_LIMITE,
                             headers={"Retry-After": str(erro.retry_after)})
    return HTTPException(status_code=503, detail=MSG_INDISPONIVEL)


def criar_limitador(colecao, segredo, relogio=time.time, executar_em_thread=run_in_threadpool):
    return Limitador(ArmazenamentoMongo(colecao), derivar_chave(segredo), relogio, executar_em_thread)


# --------------------------------------------------------------------------- regras por rota

def _p(nome):
    return POLITICAS[nome]


def regras_login(ip, email):
    email_n = normalizar_email(email)
    return [(_p("login_ip"), "ip", ip), (_p("login_par"), "ip+email", ip + "\x00" + email_n)]


def regras_google(ip):
    return [(_p("google_ip"), "ip", ip)]


def regras_recuperacao_ip(ip):
    return [(_p("recuperacao_ip"), "ip", ip)]


def regras_recuperacao_email(email):
    return [(_p("recuperacao_email"), "email", normalizar_email(email))]


def regras_redefinicao(ip):
    return [(_p("redefinicao_ip"), "ip", ip)]


def regras_cadastro(ip):
    # Hora antes do dia: rejeições pelo limite horário não consomem a cota diária, que passa a
    # limitar as solicitações efetivamente admitidas; o Retry-After cobre o dia se ele também
    # estiver esgotado.
    return [(_p("cadastro_ip_hora"), "ip", ip), (_p("cadastro_ip_dia"), "ip", ip)]


class Protecao:
    """Ponto único usado pelas rotas: resolve o IP, aplica as regras e converte em HTTP."""

    def __init__(self, limitador, config_proxy):
        self.limitador = limitador
        self.config_proxy = config_proxy

    def ip(self, request):
        return ip_da_requisicao(request, self.config_proxy)

    def _sync(self, regras):
        try:
            self.limitador.verificar(regras)
        except (LimiteExcedido, ArmazenamentoIndisponivel) as erro:
            raise erro_http(erro) from None

    async def _async(self, regras):
        try:
            await self.limitador.verificar_async(regras)
        except (LimiteExcedido, ArmazenamentoIndisponivel) as erro:
            raise erro_http(erro) from None

    async def login(self, request, email):
        await self._async(regras_login(self.ip(request), email))

    async def google(self, request):
        await self._async(regras_google(self.ip(request)))

    async def recuperacao(self, request, email):
        """429 pelo limite de IP; devolve False (sem 429) quando o limite do e-mail se esgota,
        para que a rota mantenha a resposta genérica sem enviar e-mail."""
        await self._async(regras_recuperacao_ip(self.ip(request)))
        try:
            await self.limitador.verificar_async(regras_recuperacao_email(email))
        except LimiteExcedido:
            return False
        except ArmazenamentoIndisponivel:
            raise erro_http(ArmazenamentoIndisponivel()) from None
        return True

    def redefinicao(self, request):
        self._sync(regras_redefinicao(self.ip(request)))

    def cadastro(self, request):
        self._sync(regras_cadastro(self.ip(request)))


def criar_protecao(colecao, segredo, environ=None, relogio=time.time, executar_em_thread=run_in_threadpool):
    """Chamada na importação das rotas: configuração inválida impede a inicialização."""
    return Protecao(criar_limitador(colecao, segredo, relogio, executar_em_thread),
                    ConfigProxy.do_ambiente(environ))
