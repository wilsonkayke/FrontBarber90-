"""Verificações estáticas do segredo JWT.

Os arquivos são apenas lidos e analisados com `ast`; nenhum módulo da
aplicação é importado ou executado. Nenhum valor encontrado é exibido
(apenas arquivo e linha). Somente arquivos *.py de app/ e da raiz do backend
são lidos; arquivos de ambiente nunca são abertos.

Arquivos com erro de sintaxe: somente os listados em KNOWN_UNPARSEABLE são
tolerados, e apenas para eles se aplica uma varredura textual. A varredura
textual é mais fraca que a análise AST (não reconhece chamadas em várias
linhas nem nomes indiretos) e não a substitui.
"""

import ast
import re
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
APP_DIR = BACKEND_DIR / "app"
CONFIG_FILE = APP_DIR / "utils" / "jwt_config.py"
MAIN_FILE = APP_DIR / "main.py"

SECRET_NAMES = ("SECRET", "PASSWORD", "API_KEY")


def _python_sources():
    files = sorted(APP_DIR.rglob("*.py")) + sorted(BACKEND_DIR.glob("*.py"))
    return [f for f in files if "__pycache__" not in f.parts]


# Erros de sintaxe preexistentes, fora do escopo destas verificações (não corrigidos aqui).
# A correção futura do arquivo é permitida: a lista é um teto, não uma exigência.
KNOWN_UNPARSEABLE = {
    # Linha 100: "':' expected after dictionary key". Arquivo não importado
    # pela aplicação (nenhuma referência em app/).
    "app/routes/estudo.py",
}


def _parse(path):
    """Árvore sintática do arquivo, ou None se ele não puder ser analisado."""
    try:
        return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError:
        return None


def _unparseable_files():
    return {_rel(p) for p in _python_sources() if _parse(p) is None}


def test_nenhum_arquivo_novo_com_erro_de_sintaxe():
    """Qualquer arquivo com erro de sintaxe fora de KNOWN_UNPARSEABLE reprova."""
    assert sorted(_unparseable_files() - KNOWN_UNPARSEABLE) == []


def test_arquivos_da_correcao_sao_analisaveis():
    arquivos = [CONFIG_FILE, MAIN_FILE, APP_DIR / "utils" / "jwt_handler.py",
                APP_DIR / "dependencies" / "auth.py"]
    assert [_rel(p) for p in arquivos if _parse(p) is None] == []
    assert not ({_rel(p) for p in arquivos} & KNOWN_UNPARSEABLE)


# Varredura textual usada apenas para os arquivos de KNOWN_UNPARSEABLE que
# continuarem sem poder ser analisados.
_TEXT_DEFAULT_SECRET = re.compile(
    r"""(getenv|environ\.get)\(\s*["'][A-Z_]*(SECRET|PASSWORD|API_KEY)[A-Z_]*["']\s*,"""
)
_TEXT_SECRET_KEY = re.compile(r"""["']SECRET_KEY["']""")


def _text_matches(path, pattern):
    text = path.read_text(encoding="utf-8")
    return [
        f"{_rel(path)}:{n}"
        for n, line in enumerate(text.splitlines(), 1)
        if pattern.search(line)
    ]


def test_arquivos_nao_analisaveis_conhecidos_verificados_textualmente():
    nao_analisaveis = [
        p for p in _python_sources()
        if _rel(p) in KNOWN_UNPARSEABLE and _parse(p) is None
    ]
    ocorrencias = []
    for path in nao_analisaveis:
        ocorrencias += _text_matches(path, _TEXT_DEFAULT_SECRET)
        if path != CONFIG_FILE:
            ocorrencias += _text_matches(path, _TEXT_SECRET_KEY)
    assert ocorrencias == []


def _rel(path):
    return path.relative_to(BACKEND_DIR).as_posix()


def _is_env_read(call):
    """os.getenv(...), getenv(...), os.environ.get(...), environ.get(...)."""
    func = call.func
    if isinstance(func, ast.Attribute) and func.attr == "getenv":
        return True
    if isinstance(func, ast.Name) and func.id == "getenv":
        return True
    if isinstance(func, ast.Attribute) and func.attr == "get":
        value = func.value
        if isinstance(value, ast.Attribute) and value.attr == "environ":
            return True
        if isinstance(value, ast.Name) and value.id == "environ":
            return True
    return False


def test_nenhum_segredo_lido_com_valor_padrao():
    ocorrencias = []
    for path in _python_sources():
        tree = _parse(path)
        if tree is None:
            continue  # conhecido: varredura textual; novo: reprova em test_nenhum_arquivo_novo_com_erro_de_sintaxe
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and _is_env_read(node)):
                continue
            if not node.args or not isinstance(node.args[0], ast.Constant):
                continue
            name = str(node.args[0].value).upper()
            has_default = len(node.args) > 1 or any(k.arg == "default" for k in node.keywords)
            if has_default and any(s in name for s in SECRET_NAMES):
                ocorrencias.append(f"{_rel(path)}:{node.lineno}")
    assert ocorrencias == []


def test_secret_key_lida_somente_na_configuracao_centralizada():
    arquivos = []
    for path in _python_sources():
        tree = _parse(path)
        if path == CONFIG_FILE or tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value == "SECRET_KEY":
                arquivos.append(f"{_rel(path)}:{node.lineno}")
    assert arquivos == []


def test_configuracao_centralizada_existe_e_le_secret_key():
    assert CONFIG_FILE.is_file()
    leituras = [
        node
        for node in ast.walk(_parse(CONFIG_FILE))
        if isinstance(node, ast.Call) and _is_env_read(node)
    ]
    leituras_secret = [
        n for n in leituras
        if n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value == "SECRET_KEY"
    ]
    assert len(leituras_secret) == 1
    assert len(leituras_secret[0].args) == 1 and not leituras_secret[0].keywords


def test_modulos_jwt_nao_dependem_de_banco_nem_de_servicos_externos():
    proibidos = ("app.db", "app.routes", "app.services", "app.websocket",
                 "app.utils.email_service", "app.main", "pymongo", "motor", "dotenv")
    arquivos = [
        CONFIG_FILE,
        APP_DIR / "utils" / "jwt_handler.py",
        APP_DIR / "dependencies" / "auth.py",
    ]
    violacoes = []
    for path in arquivos:
        if not path.is_file():
            violacoes.append(f"{_rel(path)}: inexistente")
            continue
        for node in ast.walk(_parse(path)):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                if any(name == p or name.startswith(p + ".") for p in proibidos):
                    violacoes.append(f"{_rel(path)}:{node.lineno}")
    assert violacoes == []


def _call_name(stmt):
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        func = stmt.value.func
        if isinstance(func, ast.Name):
            return func.id
        if isinstance(func, ast.Attribute):
            return func.attr
    return None


def test_main_valida_configuracao_jwt_antes_de_importar_routers():
    """Verificação estática da ordem de inicialização (a execução real da
    inicialização não é coberta por esta suíte)."""
    body = _parse(MAIN_FILE).body

    def first_index(predicate):
        return next((i for i, stmt in enumerate(body) if predicate(stmt)), None)

    def imports_app_module(stmt):
        return isinstance(stmt, ast.ImportFrom) and (stmt.module or "").startswith(
            ("app.routes", "app.websocket", "app.services", "app.db")
        )

    first_app_import = first_index(imports_app_module)
    load_env = first_index(lambda s: _call_name(s) == "load_dotenv")
    validate = first_index(lambda s: _call_name(s) == "get_jwt_settings")

    assert first_app_import is not None
    assert load_env is not None and load_env < first_app_import
    assert validate is not None and load_env < validate < first_app_import


def test_main_carrega_env_por_caminho_explicito_sem_sobrescrever():
    """load_dotenv em main.py recebe caminho explícito derivado de
    __file__ (backend/.env), sem busca automática, com override=False."""
    tree = _parse(MAIN_FILE)
    calls = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and ((isinstance(n.func, ast.Name) and n.func.id == "load_dotenv")
             or (isinstance(n.func, ast.Attribute) and n.func.attr == "load_dotenv"))
    ]
    assert len(calls) == 1
    call = calls[0]
    kwargs = {k.arg: k.value for k in call.keywords}

    path_expr = kwargs.get("dotenv_path", call.args[0] if call.args else None)
    assert path_expr is not None
    assert not (isinstance(path_expr, ast.Constant) and path_expr.value is None)

    override = kwargs.get("override")
    assert isinstance(override, ast.Constant) and override.value is False

    # O caminho é derivado de __file__ (independente do diretório de execução)
    # e aponta para o arquivo ".env" do diretório do backend.
    def names_in(expr):
        return {n.id for n in ast.walk(expr) if isinstance(n, ast.Name)}

    assignments = {
        t.id: s.value
        for s in tree.body if isinstance(s, ast.Assign)
        for t in s.targets if isinstance(t, ast.Name)
    }
    expanded = set(names_in(path_expr))
    for name in list(expanded):
        if name in assignments:
            expanded |= names_in(assignments[name])
    assert "__file__" in expanded
    assert any(isinstance(n, ast.Constant) and n.value == ".env" for n in ast.walk(path_expr))
    assert "getcwd" not in {
        n.attr for n in ast.walk(path_expr) if isinstance(n, ast.Attribute)
    }
