"""Evidências de que a trava de isolamento (conftest.py) está ativa.

Cada teste confirma primeiro que o objeto testado é a versão bloqueada da
trava e só então o invoca, para que uma falha da trava não resulte em
conexão, subprocesso ou leitura de arquivo reais.
"""

import importlib
import os
import socket
import subprocess
import sys

import pytest

import conftest
from conftest import FORBIDDEN_MODULES, SENSITIVE_ENV_VARS, IsolationViolation

LOCAL_UNREACHABLE = "mongodb://127.0.0.1:1"


@pytest.mark.parametrize("module_name", FORBIDDEN_MODULES)
def test_importacao_de_modulos_proibidos_e_bloqueada(module_name):
    assert module_name not in sys.modules
    with pytest.raises(ImportError):
        importlib.import_module(module_name)


def test_verificacao_de_modulos_ja_carregados():
    conftest.ensure_no_forbidden_loaded(["os", "app.utils.jwt_config", "pymongo"])
    for nome in ("app.main", "app.db.mongo_connection", "motor.motor_asyncio"):
        with pytest.raises(IsolationViolation):
            conftest.ensure_no_forbidden_loaded(["os", nome])


def test_nenhum_modulo_proibido_carregado_no_processo():
    assert [name for name in sys.modules if conftest.is_forbidden(name)] == []


def test_exigencia_de_plugins_desativados():
    assert os.environ.get("PYTEST_DISABLE_PLUGIN_AUTOLOAD") == "1"
    conftest.require_plugin_autoload_disabled({"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"})
    for environ in ({}, {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "0"}, {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": ""}):
        with pytest.raises(IsolationViolation):
            conftest.require_plugin_autoload_disabled(environ)


def _resolve(path):
    module_name, attr = path.rsplit(".", 1)
    return getattr(importlib.import_module(module_name), attr)


@pytest.mark.parametrize(
    "path",
    [
        "pymongo.MongoClient",
        "pymongo.mongo_client.MongoClient",
        "pymongo.synchronous.mongo_client.MongoClient",
    ],
)
def test_caminhos_do_mongo_client_bloqueados(path):
    cls = _resolve(path)
    assert cls is conftest.BlockedMongoClient
    with pytest.raises(IsolationViolation):
        cls(LOCAL_UNREACHABLE)


@pytest.mark.parametrize(
    "path",
    [
        "pymongo.AsyncMongoClient",
        "pymongo.asynchronous.mongo_client.AsyncMongoClient",
    ],
)
def test_caminhos_do_async_mongo_client_bloqueados(path):
    cls = _resolve(path)
    assert cls is conftest.BlockedAsyncMongoClient
    with pytest.raises(IsolationViolation):
        cls(LOCAL_UNREACHABLE)


def test_importacao_direta_do_mongo_client_recebe_versao_bloqueada():
    from pymongo import MongoClient
    from pymongo.synchronous.mongo_client import MongoClient as SyncClient

    assert MongoClient is conftest.BlockedMongoClient
    assert SyncClient is conftest.BlockedMongoClient


def test_nenhuma_referencia_real_ao_cliente_nos_modulos_pymongo():
    reais = []
    for name, module in list(sys.modules.items()):
        if module is None or not (name == "pymongo" or name.startswith("pymongo.")):
            continue
        for attr in ("MongoClient", "AsyncMongoClient"):
            value = getattr(module, attr, None)
            if isinstance(value, type) and value not in (
                conftest.BlockedMongoClient,
                conftest.BlockedAsyncMongoClient,
            ):
                reais.append(f"{name}.{attr}")
    assert reais == []
    assert "pymongo.synchronous.mongo_client.MongoClient" in conftest.PATCHED_CLIENT_REFERENCES
    assert "pymongo.asynchronous.mongo_client.AsyncMongoClient" in conftest.PATCHED_CLIENT_REFERENCES


@pytest.mark.parametrize("function_name", conftest.DOTENV_BLOCKED_FUNCTIONS)
def test_funcoes_do_dotenv_bloqueadas(function_name):
    import dotenv
    import dotenv.main

    for module in (dotenv, dotenv.main):
        fn = getattr(module, function_name)
        assert fn is conftest._blocked_dotenv
        with pytest.raises(IsolationViolation):
            fn()


def test_subprocessos_bloqueados():
    assert subprocess.Popen is conftest.BlockedPopen
    assert os.system is conftest.blocked_process
    assert os.popen is conftest.blocked_process
    with pytest.raises(IsolationViolation):
        subprocess.Popen(["comando-inexistente-barberflow"])
    with pytest.raises(IsolationViolation):
        subprocess.run(["comando-inexistente-barberflow"])
    with pytest.raises(IsolationViolation):
        os.system("comando-inexistente-barberflow")
    with pytest.raises(IsolationViolation):
        os.popen("comando-inexistente-barberflow")


def test_rede_bloqueada():
    assert socket.create_connection is conftest.blocked_network
    assert socket.getaddrinfo is conftest.blocked_network
    assert socket.socket.connect is conftest.blocked_network
    assert socket.socket.connect_ex is conftest.blocked_network
    with pytest.raises(IsolationViolation):
        socket.create_connection(("127.0.0.1", 1))
    with pytest.raises(IsolationViolation):
        socket.getaddrinfo("localhost", 80)
    sock = socket.socket()
    try:
        with pytest.raises(IsolationViolation):
            sock.connect(("127.0.0.1", 1))
        with pytest.raises(IsolationViolation):
            sock.connect_ex(("127.0.0.1", 1))
    finally:
        sock.close()


def test_variaveis_sensiveis_ausentes_no_processo():
    presentes = [name for name in SENSITIVE_ENV_VARS if name in os.environ]
    assert presentes == []
