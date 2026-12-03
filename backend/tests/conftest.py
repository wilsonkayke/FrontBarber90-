"""Trava de isolamento dos testes unitários e estáticos do backend.

Este arquivo é carregado pelo Pytest antes da coleta dos módulos de teste,
portanto antes de qualquer importação da aplicação. Ele:

1. exige PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 (plugins externos não carregados);
2. remove do processo as variáveis sensíveis (SECRET_KEY, MONGO_URL, ...);
3. interrompe a execução se algum módulo proibido já estiver carregado e
   bloqueia a importação desses módulos (app.main, app.db, app.routes,
   app.services, app.websocket, app.utils.email_service, create_admin, motor);
4. substitui MongoClient e AsyncMongoClient do PyMongo, em todos os módulos
   pymongo.* carregados, por classes que falham ao ser instanciadas;
5. bloqueia a leitura e escrita de arquivos .env pelo python-dotenv;
6. bloqueia a criação de subprocessos (subprocess.Popen, os.system, os.popen);
7. bloqueia conexões TCP e resolução de nomes (socket).

Limitações conhecidas (não é um sandbox de segurança nem isolamento completo
da aplicação; protege contra acessos acidentais pelos módulos testados):

- não bloqueia envio UDP (socket.sendto/sendmsg), socket.gethostbyname
  nem o módulo de baixo nível _socket;
- não impede o carregamento deliberado de código por caminho de arquivo
  (importlib.util.spec_from_file_location, runpy), que não passa pelo
  bloqueio de importação;
- não bloqueia os.spawn*, os.exec* nem os.startfile;
- vale apenas para o processo do Pytest; o carregamento automático de plugins
  é verificado aqui, mas os plugins carregam antes deste arquivo — a exigência
  da variável impede que a suíte prossiga sem ela;
- referências guardadas por código de terceiros antes da instalação da trava
  não são alcançadas (verificado: nenhum módulo proibido carregado antes).
"""

import importlib.abc
import os
import socket
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


class IsolationViolation(RuntimeError):
    """Tentativa de acessar recurso proibido durante os testes."""


# 1. Carregamento automático de plugins desativado.
def require_plugin_autoload_disabled(environ):
    if environ.get("PYTEST_DISABLE_PLUGIN_AUTOLOAD") != "1":
        raise IsolationViolation(
            "Execute os testes com PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "
            "(carregamento automático de plugins desativado)."
        )


require_plugin_autoload_disabled(os.environ)

# 2. Variáveis sensíveis fora do processo de testes.
SENSITIVE_ENV_VARS = (
    "SECRET_KEY",
    "ACCESS_TOKEN_EXPIRE_MINUTES",
    "MONGO_URL",
    "RESEND_API_KEY",
)
for _name in SENSITIVE_ENV_VARS:
    os.environ.pop(_name, None)

# 3. Módulos proibidos.
FORBIDDEN_MODULES = (
    "app.main",
    "app.db",
    "app.routes",
    "app.services",
    "app.websocket",
    "app.utils.email_service",
    "create_admin",
    "motor",
)


def is_forbidden(module_name):
    return any(
        module_name == blocked or module_name.startswith(blocked + ".")
        for blocked in FORBIDDEN_MODULES
    )


def ensure_no_forbidden_loaded(loaded_module_names):
    already = sorted(name for name in loaded_module_names if is_forbidden(name))
    if already:
        raise IsolationViolation(
            "Módulos proibidos já carregados antes da trava: " + ", ".join(already)
        )


class _ForbiddenImportFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if is_forbidden(fullname):
            raise ImportError(
                f"Importação bloqueada pela trava de isolamento: {fullname}"
            )
        return None


ensure_no_forbidden_loaded(list(sys.modules))
sys.meta_path.insert(0, _ForbiddenImportFinder())


# 4. Clientes MongoDB bloqueados em todos os módulos pymongo.* carregados.
class BlockedMongoClient:
    def __init__(self, *args, **kwargs):
        raise IsolationViolation("Criação de cliente MongoDB bloqueada nos testes")


class BlockedAsyncMongoClient:
    def __init__(self, *args, **kwargs):
        raise IsolationViolation("Criação de cliente MongoDB assíncrono bloqueada nos testes")


import pymongo  # noqa: E402  (carrega pymongo.synchronous e pymongo.asynchronous)
import pymongo.asynchronous.mongo_client  # noqa: E402
import pymongo.mongo_client  # noqa: E402
import pymongo.synchronous.mongo_client  # noqa: E402

_REAL_CLIENTS = {
    pymongo.synchronous.mongo_client.MongoClient: BlockedMongoClient,
    pymongo.asynchronous.mongo_client.AsyncMongoClient: BlockedAsyncMongoClient,
}

PATCHED_CLIENT_REFERENCES = []
for _mod_name, _mod in list(sys.modules.items()):
    if _mod is None or not (_mod_name == "pymongo" or _mod_name.startswith("pymongo.")):
        continue
    for _attr in ("MongoClient", "AsyncMongoClient"):
        _value = getattr(_mod, _attr, None)
        if _value in _REAL_CLIENTS:
            setattr(_mod, _attr, _REAL_CLIENTS[_value])
            PATCHED_CLIENT_REFERENCES.append(f"{_mod_name}.{_attr}")
del _REAL_CLIENTS


# 5. Arquivos .env bloqueados (leitura, busca e escrita).
def _blocked_dotenv(*args, **kwargs):
    raise IsolationViolation("Acesso a arquivo .env bloqueado nos testes")


import dotenv  # noqa: E402
import dotenv.main  # noqa: E402

DOTENV_BLOCKED_FUNCTIONS = (
    "load_dotenv",
    "dotenv_values",
    "find_dotenv",
    "get_key",
    "set_key",
    "unset_key",
)
for _module in (dotenv, dotenv.main):
    for _fn in DOTENV_BLOCKED_FUNCTIONS:
        setattr(_module, _fn, _blocked_dotenv)


# 6. Subprocessos bloqueados. Popen continua sendo uma classe (há módulos da
# biblioteca padrão que a estendem, ex.: asyncio.windows_utils).
class BlockedPopen(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        raise IsolationViolation("Criação de subprocesso bloqueada nos testes")

    def __del__(self):
        pass


def blocked_process(*args, **kwargs):
    raise IsolationViolation("Criação de subprocesso bloqueada nos testes")


subprocess.Popen = BlockedPopen
os.system = blocked_process
os.popen = blocked_process


# 7. Rede bloqueada (TCP e resolução de nomes).
def blocked_network(*args, **kwargs):
    raise IsolationViolation("Acesso à rede bloqueado nos testes")


socket.socket.connect = blocked_network
socket.socket.connect_ex = blocked_network
socket.create_connection = blocked_network
socket.getaddrinfo = blocked_network
