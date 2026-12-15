"""Ponto de entrada versionado (app.servidor) — achados P01/P03 da limitação de taxa.

Sem banco, sem rede, sem subprocessos e sem importar app.main: a configuração efetiva do
Uvicorn é construída com uma aplicação ASGI falsa quando é preciso carregá-la.
"""
import ast
import importlib
import pathlib
import sys

import pytest
import uvicorn
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app import servidor

ARQUIVO = pathlib.Path(servidor.__file__)
VARIAVEIS = ("PORT", "FORWARDED_ALLOW_IPS", "WEB_CONCURRENCY", "RATE_LIMIT_PROXY_MODE",
             "RATE_LIMIT_PROXY_HOPS", "RATE_LIMIT_TRUSTED_PROXIES")


@pytest.fixture(autouse=True)
def ambiente_limpo(monkeypatch):
    for nome in VARIAVEIS:
        monkeypatch.delenv(nome, raising=False)
    # Config.__init__ aplica dictConfig global; os testes não precisam alterar o logging do processo.
    monkeypatch.setattr(uvicorn.Config, "configure_logging", lambda self: None)


class ServidorFalso:
    criados = []

    def __init__(self, config, iniciar=True):
        self.config, self.started, self._iniciar = config, False, iniciar
        ServidorFalso.criados.append(self)

    def run(self):
        self.started = self._iniciar


def _falso(iniciar=True):
    ServidorFalso.criados = []
    return lambda config: ServidorFalso(config, iniciar)


async def _app_falsa(scope, receive, send):  # pragma: no cover - nunca chamada
    raise AssertionError


def _carregada(opcoes, **extra):
    config = uvicorn.Config(**{**opcoes, "app": _app_falsa, "log_config": None, **extra})
    config.load()
    return config


# ------------------------------------------------------------------------------------------ importação

def test_modulo_sem_chamadas_no_nivel_superior():
    arvore = ast.parse(ARQUIVO.read_text(encoding="utf-8"))
    permitidos = (ast.Import, ast.ImportFrom, ast.Assign, ast.FunctionDef, ast.ClassDef)
    for no in arvore.body:
        if isinstance(no, ast.Expr) and isinstance(no.value, ast.Constant):
            continue                                            # docstring
        if isinstance(no, ast.If):
            assert ast.unparse(no.test) == "__name__ == '__main__'"
            continue
        assert isinstance(no, permitidos), ast.unparse(no)
        if isinstance(no, ast.Assign):
            assert isinstance(no.value, ast.Constant)


def test_importacao_nao_inicia_servidor_nem_importa_a_aplicacao(monkeypatch):
    chamadas = []
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, *a, **k: chamadas.append(1))
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: chamadas.append(2))
    monkeypatch.delitem(sys.modules, "app.servidor")
    modulo = importlib.import_module("app.servidor")
    assert chamadas == []
    assert "app.main" not in sys.modules
    assert modulo.APLICACAO == "app.main:app"


def test_uvicorn_importado_somente_dentro_de_main():
    arvore = ast.parse(ARQUIVO.read_text(encoding="utf-8"))
    no_topo = {a.name for n in arvore.body if isinstance(n, ast.Import) for a in n.names}
    assert "uvicorn" not in no_topo
    main = next(n for n in arvore.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    assert any(isinstance(n, ast.Import) and n.names[0].name == "uvicorn" for n in ast.walk(main))


# ------------------------------------------------------------------------------------------ configuração

def test_padroes_seguros():
    assert servidor.opcoes([], {}) == {"app": "app.main:app", "host": "127.0.0.1", "port": 8000,
                                       "proxy_headers": False, "workers": 1}


def test_porta_do_ambiente():
    assert servidor.opcoes([], {"PORT": "10000"})["port"] == 10000


def test_argumento_porta_tem_precedencia_sobre_o_ambiente():
    assert servidor.opcoes(["--port", "8010"], {"PORT": "10000"})["port"] == 8010


@pytest.mark.parametrize("host", ["0.0.0.0", "127.0.0.1", "::", "::1"])
def test_host_ip_literal(host):
    assert servidor.opcoes(["--host", host], {})["host"] == host


@pytest.mark.parametrize("valor", ["", " ", "abc", "0", "65536", "-1", "80.0", "123456", "٣", "1e3", "+80"])
def test_porta_invalida_no_ambiente(valor, capsys):
    criar = _falso()
    assert servidor.main([], {"PORT": valor}, servidor=criar) == 2
    assert ServidorFalso.criados == []
    erro = capsys.readouterr().err
    assert "PORT deve ser um inteiro" in erro and "Traceback" not in erro


@pytest.mark.parametrize("valor", ["abc", "0", "65536", "", "8 0"])
def test_porta_invalida_no_argumento(valor):
    assert servidor.main(["--port", valor], {}, servidor=_falso()) == 2
    assert ServidorFalso.criados == []


@pytest.mark.parametrize("host", ["localhost", "", "0.0.0.0.0", "exemplo.invalid", "1.2.3"])
def test_host_invalido(host, capsys):
    assert servidor.main(["--host", host], {}, servidor=_falso()) == 2
    assert ServidorFalso.criados == []
    assert "--host deve ser um endereço IP literal" in capsys.readouterr().err


@pytest.mark.parametrize("env", [
    {"RATE_LIMIT_PROXY_MODE": "proxy"},
    {"RATE_LIMIT_PROXY_MODE": "hops"},
    {"RATE_LIMIT_PROXY_MODE": "hops", "RATE_LIMIT_PROXY_HOPS": "0"},
    {"RATE_LIMIT_PROXY_MODE": "hops", "RATE_LIMIT_PROXY_HOPS": "6"},
    {"RATE_LIMIT_PROXY_MODE": "cidrs"},
    {"RATE_LIMIT_PROXY_MODE": "cidrs", "RATE_LIMIT_TRUSTED_PROXIES": "0.0.0.0/0"},
    {"RATE_LIMIT_PROXY_MODE": "cidrs", "RATE_LIMIT_TRUSTED_PROXIES": "nao-e-rede"},
])
def test_configuracao_do_limitador_invalida_impede_a_inicializacao(env, capsys):
    assert servidor.main([], env, servidor=_falso()) == 2
    assert ServidorFalso.criados == []
    assert "Configuração de inicialização inválida" in capsys.readouterr().err


@pytest.mark.parametrize("env", [
    {}, {"RATE_LIMIT_PROXY_MODE": "none"},
    {"RATE_LIMIT_PROXY_MODE": "hops", "RATE_LIMIT_PROXY_HOPS": "1"},
    {"RATE_LIMIT_PROXY_MODE": "cidrs", "RATE_LIMIT_TRUSTED_PROXIES": "10.0.0.0/8, 192.0.2.0/24"},
])
def test_configuracoes_validas_do_limitador(env):
    assert servidor.opcoes([], env)["proxy_headers"] is False


@pytest.mark.parametrize("argv", [
    ["--proxy-headers"], ["--forwarded-allow-ips", "*"], ["--forwarded-allow-ips=*"], ["--workers", "2"],
    ["--proxy"], ["--ho", "0.0.0.0"], ["--reload"], ["app.main:app"],
])
def test_linha_de_comando_nao_reativa_proxy_nem_altera_outras_opcoes(argv):
    with pytest.raises(SystemExit) as exc:
        servidor.main(argv, {}, servidor=_falso())
    assert exc.value.code == 2
    assert ServidorFalso.criados == []


# ------------------------------------------------------------------------------------------ FORWARDED_ALLOW_IPS

@pytest.mark.parametrize("valor", [None, "10.0.0.1", "127.0.0.1", "*"])
def test_forwarded_allow_ips_nao_reativa_o_tratamento_de_proxy(valor, monkeypatch):
    if valor is not None:
        monkeypatch.setenv("FORWARDED_ALLOW_IPS", valor)
    assert servidor.main([], {}, servidor=_falso()) == 0
    (criado,) = ServidorFalso.criados
    assert criado.config.proxy_headers is False
    carregada = _carregada(servidor.opcoes([], {}))
    assert not isinstance(carregada.loaded_app, ProxyHeadersMiddleware)


def test_controle_uvicorn_padrao_com_asterisco_confia_em_todos(monkeypatch):
    """Comportamento do ponto de entrada antigo (uvicorn app.main:app): com '*' o middleware confia em qualquer par."""
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    padrao = {k: v for k, v in servidor.opcoes([], {}).items() if k != "proxy_headers"}
    carregada = _carregada(padrao)
    assert carregada.proxy_headers is True
    assert isinstance(carregada.loaded_app, ProxyHeadersMiddleware)
    assert carregada.loaded_app.trusted_hosts.always_trust is True


def test_controle_uvicorn_padrao_confia_no_loopback():
    padrao = {k: v for k, v in servidor.opcoes([], {}).items() if k != "proxy_headers"}
    carregada = _carregada(padrao)
    assert isinstance(carregada.loaded_app, ProxyHeadersMiddleware)
    confiaveis = carregada.loaded_app.trusted_hosts
    assert confiaveis.always_trust is False and "127.0.0.1" in confiaveis


# ------------------------------------------------------------------------------------------ main

def test_web_concurrency_ignorada(monkeypatch):
    monkeypatch.setenv("WEB_CONCURRENCY", "4")
    assert servidor.main([], {}, servidor=_falso()) == 0
    assert ServidorFalso.criados[0].config.workers == 1


def test_main_entrega_configuracao_validada_ao_uvicorn():
    assert servidor.main(["--host", "0.0.0.0"], {"PORT": "10000"}, servidor=_falso()) == 0
    config = ServidorFalso.criados[0].config
    assert (config.app, config.host, config.port, config.proxy_headers, config.workers) == \
        ("app.main:app", "0.0.0.0", 10000, False, 1)


def test_main_falha_de_inicializacao_retorna_3():
    assert servidor.main([], {}, servidor=_falso(iniciar=False)) == 3


def test_main_recusa_configuracao_efetiva_com_proxy_ativo(monkeypatch, capsys):
    original = uvicorn.Config.__init__

    def forcado(self, *a, **k):
        original(self, *a, **k)
        self.proxy_headers = True
    monkeypatch.setattr(uvicorn.Config, "__init__", forcado)
    assert servidor.main([], {}, servidor=_falso()) == 2
    assert ServidorFalso.criados == []
    assert "tratamento de proxy do Uvicorn ativo" in capsys.readouterr().err


def test_mensagens_de_erro_nao_repetem_valores_recebidos(capsys):
    servidor.main(["--port", "porta-sintetica-xyz"], {}, servidor=_falso())
    servidor.main(["--host", "host-sintetico-xyz"], {}, servidor=_falso())
    servidor.main([], {"RATE_LIMIT_PROXY_MODE": "modo-sintetico-xyz"}, servidor=_falso())
    assert "sintetico-xyz" not in capsys.readouterr().err
