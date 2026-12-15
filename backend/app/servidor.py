"""Ponto de entrada versionado do backend (limitação de taxa — achados P01 e P03).

Uso, a partir do diretório ``backend``::

    python -m app.servidor [--host ENDERECO_IP] [--port PORTA]

Por que existe:
o Uvicorn trata cabeçalhos de proxy por padrão (``proxy_headers=True``) e confia nos
endereços de ``FORWARDED_ALLOW_IPS`` (padrão ``127.0.0.1``). Quando confia na conexão,
reescreve ``request.client`` a partir do ``X-Forwarded-For`` antes que o limitador de
taxa veja a requisição — com conexão local (P01) ou com ``FORWARDED_ALLOW_IPS='*'`` (P03)
o cliente escolhe a própria identidade. Aqui o tratamento de proxy do Uvicorn fica
**sempre desligado** e o limitador (``app.utils.rate_limit``) é a única autoridade sobre
o endereço do cliente, conforme ``RATE_LIMIT_PROXY_MODE`` (``none`` por padrão).

Garantias:
- ``proxy_headers=False`` explícito e conferido na configuração efetiva do Uvicorn; não há
  opção de linha de comando nem variável de ambiente que o reative. ``FORWARDED_ALLOW_IPS``
  é aceita, mas não tem efeito (o Uvicorn só a usa com ``proxy_headers`` ligado).
- Porta: ``--port``; na ausência, a variável ``PORT`` (fornecida pelo ambiente de
  hospedagem); na ausência de ambas, 8000. Host: ``--host`` (endereço IP literal);
  padrão ``127.0.0.1``.
- Um único processo (``workers=1``): ``WEB_CONCURRENCY`` é ignorada, pois o gerenciador
  de WebSocket é mantido em memória.
- Configuração inválida (porta, host ou variáveis ``RATE_LIMIT_*``) encerra com código 2
  antes de importar a aplicação; nada é iniciado durante a importação deste módulo.

Limitações: no modo ``none`` atrás de um proxy reverso, todos os clientes compartilham o
endereço do proxy (limites coletivos). Os modos ``hops`` e ``cidrs`` exigem topologia
verificada (pré-condições em ``app.utils.rate_limit``). Outros pontos de entrada — por
exemplo ``uvicorn app.main:app`` — **não** aplicam esta configuração e não devem ser
usados na implantação.
"""
import argparse
import ipaddress
import os
import sys

from app.utils.rate_limit import ConfigProxy, ConfiguracaoInvalida

APLICACAO = "app.main:app"
HOST_PADRAO = "127.0.0.1"
PORTA_PADRAO = 8000

CODIGO_CONFIGURACAO_INVALIDA = 2
CODIGO_FALHA_INICIALIZACAO = 3


class ErroInicializacao(ValueError):
    """Configuração de inicialização inválida (mensagem sem valores recebidos)."""


def _porta(texto, origem):
    valor = texto.strip() if isinstance(texto, str) else ""
    if not (valor.isascii() and valor.isdigit() and len(valor) <= 5):
        raise ErroInicializacao(f"{origem} deve ser um inteiro de 1 a 65535.")
    numero = int(valor)
    if not 1 <= numero <= 65535:
        raise ErroInicializacao(f"{origem} deve ser um inteiro de 1 a 65535.")
    return numero


def _host(texto):
    try:
        return str(ipaddress.ip_address(texto.strip()))
    except ValueError:
        raise ErroInicializacao("--host deve ser um endereço IP literal.") from None


def _analisador():
    analisador = argparse.ArgumentParser(
        prog="python -m app.servidor",
        description="Inicia o backend com o tratamento de proxy do Uvicorn desligado.",
        allow_abbrev=False,
    )
    analisador.add_argument("--host", default=HOST_PADRAO, help="endereço IP literal (padrão: 127.0.0.1)")
    analisador.add_argument("--port", default=None, help="porta (padrão: variável PORT ou 8000)")
    return analisador


def opcoes(argv=None, environ=None):
    """Opções validadas para ``uvicorn.Config``. Lança ErroInicializacao se inválidas."""
    env = os.environ if environ is None else environ
    argumentos = _analisador().parse_args(argv)
    if argumentos.port is not None:
        porta = _porta(argumentos.port, "--port")
    elif "PORT" in env:
        porta = _porta(env["PORT"], "PORT")
    else:
        porta = PORTA_PADRAO
    try:
        ConfigProxy.do_ambiente(env)
    except ConfiguracaoInvalida as exc:
        raise ErroInicializacao(str(exc)) from None
    return {
        "app": APLICACAO,
        "host": _host(argumentos.host),
        "port": porta,
        "proxy_headers": False,
        "workers": 1,
    }


def main(argv=None, environ=None, servidor=None):
    try:
        configuracao_validada = opcoes(argv, environ)
    except ErroInicializacao as exc:
        print(f"Configuração de inicialização inválida: {exc}", file=sys.stderr)
        return CODIGO_CONFIGURACAO_INVALIDA

    import uvicorn

    configuracao = uvicorn.Config(**configuracao_validada)
    if configuracao.proxy_headers is not False or configuracao.workers != 1:
        print("Configuração de inicialização inválida: tratamento de proxy do Uvicorn ativo.", file=sys.stderr)
        return CODIGO_CONFIGURACAO_INVALIDA
    instancia = (servidor or uvicorn.Server)(configuracao)
    instancia.run()
    return 0 if instancia.started else CODIGO_FALHA_INICIALIZACAO


if __name__ == "__main__":
    sys.exit(main())
