// A-05/A-06-adm: verificações estáticas do WebSocket do painel administrativo (node --test; sem dependências).
// Validação estática: não abre conexão, não executa o React e não prova atualização em tempo de execução.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const RAIZ = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const PAGINA = readFileSync(join(RAIZ, "frontend", "src", "app", "admin", "page.jsx"), "utf8");

// Bloco do useEffect do WebSocket: do comentário até o retorno de limpeza.
const INICIO = PAGINA.indexOf("// 🔌 WebSocket do administrador");
const FIM = PAGINA.indexOf("}, [autorizado]);", INICIO);
const BLOCO = PAGINA.slice(INICIO, FIM + "}, [autorizado]);".length);

// Eventos que o backend envia aos administradores (diagnóstico da Etapa 1).
const EVENTOS_ADMIN = {
  prazo_expirado: ["carregarDashboard"],
  cliente_chamado: ["carregarDashboard"],
  presenca_confirmada: ["carregarDashboard"],
  atendimento_finalizado: ["carregarDashboard", "buscarRelatorio"],
  novo_agendamento: ["carregarDashboard"],
  cliente_desistiu: ["carregarDashboard"],
};

function arquivosPy(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? (e.name === "__pycache__" ? [] : arquivosPy(join(dir, e.name)))
      : e.name.endsWith(".py") ? [join(dir, e.name)] : []);
}

// Corpo de cada case: do rótulo até o break, agrupando rótulos consecutivos.
function corposDosCases(bloco) {
  const sw = bloco.slice(bloco.indexOf("switch (mensagem.tipo)"));
  const corpos = {};
  const re = /((?:\s*case\s+"[a-z_]+"\s*:)+)([\s\S]*?)\bbreak;/g;
  let m;
  while ((m = re.exec(sw))) {
    for (const r of m[1].matchAll(/case\s+"([a-z_]+)"/g)) corpos[r[1]] = m[2];
  }
  return corpos;
}

test("bloco do WebSocket localizado", () => {
  assert.ok(INICIO > 0 && FIM > INICIO);
});

test("sem endereco fixo nem ws:// literal na pagina", () => {
  assert.equal(PAGINA.includes("127.0.0.1"), false);
  assert.equal(/["'`]wss?:\/\//.test(PAGINA), false);
});

test("URL vem do helper com NEXT_PUBLIC_API_URL original e endpoint /ws/admin", () => {
  assert.match(PAGINA, /import \{ construirUrlWebSocket \} from "\.\.\/\.\.\/lib\/wsUrl";/);
  assert.match(BLOCO, /construirUrlWebSocket\(process\.env\.NEXT_PUBLIC_API_URL, "\/ws\/admin", \{/);
  assert.equal(/construirUrlWebSocket\(API_URL/.test(BLOCO), false, "nao pode receber o API_URL com fallback");
  assert.match(BLOCO, /producao: process\.env\.NODE_ENV === "production"/);
  assert.match(BLOCO, /protocoloPagina: window\.location\.protocol/);
});

test("configuracao invalida ou sem token: retorna antes de criar a conexao, com mensagem generica", () => {
  const semToken = BLOCO.indexOf("if (!obterToken())");
  const guarda = BLOCO.indexOf("if (!destino.ok)");
  const criacao = BLOCO.indexOf("criarConexaoReconectavel({");
  assert.ok(semToken > 0 && guarda > semToken && criacao > guarda);
  const trecho = BLOCO.slice(guarda, BLOCO.indexOf("return;", guarda) + "return;".length);
  assert.match(trecho, /console\.error\("[^"$`]+"\);\s*return;$/);
  assert.equal(/destino\.(erro|url)|NEXT_PUBLIC|token/.test(trecho), false, "mensagem nao expoe configuracao nem token");
  assert.equal(/new WebSocket\(/.test(BLOCO), false, "conexao so pelo modulo de reconexao");
});

test("A-06-adm: reutiliza o modulo de reconexao com dependencias reais do navegador", () => {
  assert.match(PAGINA, /import \{ criarConexaoReconectavel \} from "\.\.\/\.\.\/lib\/wsReconectavel";/);
  assert.equal((BLOCO.match(/criarConexaoReconectavel\(/g) || []).length, 1);
  assert.match(BLOCO, /url: destino\.url,/);
  assert.match(BLOCO, /WebSocketImpl: WebSocket,/);
  assert.match(BLOCO, /agendar: \(funcao, atraso\) => setTimeout\(funcao, atraso\),/);
  assert.match(BLOCO, /cancelar: \(id\) => clearTimeout\(id\),/);
});

test("token relido do armazenamento a cada uso, nunca na URL nem em registros", () => {
  assert.match(BLOCO, /const obterToken = \(\) => \(sessao\.atual\(\) \? sessao\.token : null\);/);
  assert.match(BLOCO, /\r?\n\s*obterToken,\r?\n/);
  assert.equal(/const token\b|token: token/.test(BLOCO), false, "sem token capturado na montagem");
  assert.equal(/console\.(log|error|warn)\([^)]*token[^)]*\)/i.test(BLOCO.replace('"Token não encontrado."', "")), false);
});

test("autorizacao administrativa preservada", () => {
  assert.match(PAGINA, /if \(sessao\.perfil !== "admin"\) \{\s*router\.replace\(decidirGuarda\("admin", sessao\)\.destino\);\s*return;\s*\}\s*setAutorizado\(true\);/);
  assert.ok(BLOCO.indexOf("if (!autorizado) return;") < BLOCO.indexOf("criarConexaoReconectavel({"));
});

test("apos reconexao recarrega dashboard e relatorio de forma independente", () => {
  assert.match(BLOCO, /aoReconectar: \(\) => Promise\.allSettled\(\[carregarDashboard\(\), buscarRelatorio\(\)\]\),/);
});

test("ciclo de vida preservado: dependencia [autorizado] e parar() na limpeza", () => {
  assert.match(BLOCO, /if \(!autorizado\) return;/);
  assert.match(BLOCO, /return \(\) => \{\s*conexao\.parar\(\);\s*\};\s*\}, \[autorizado\]\);$/);
  assert.equal(/socket\.close|setInterval/.test(BLOCO), false);
});

test("os seis eventos enviados aos admins existem no backend", () => {
  const backend = arquivosPy(join(RAIZ, "backend", "app"))
    .map((p) => readFileSync(p, "utf8")).filter((t) => t.includes("enviar_para_admins")).join("\n");
  for (const tipo of Object.keys(EVENTOS_ADMIN)) {
    assert.ok(backend.includes(`"tipo": "${tipo}"`), tipo);
  }
});

test("cada evento tem case com as chamadas de atualizacao esperadas (nao so o rotulo)", () => {
  const corpos = corposDosCases(BLOCO);
  for (const [tipo, chamadas] of Object.entries(EVENTOS_ADMIN)) {
    assert.ok(tipo in corpos, `case ausente: ${tipo}`);
    for (const f of chamadas) assert.match(corpos[tipo], new RegExp(`await ${f}\\(\\);`), `${tipo} -> ${f}`);
    const extras = ["carregarDashboard", "buscarRelatorio"].filter((f) => !chamadas.includes(f) && corpos[tipo].includes(f));
    assert.deepEqual(extras, [], `${tipo}: chamada nao justificada`);
  }
});

test("default continua apenas registrando evento nao tratado", () => {
  assert.match(BLOCO, /default:\s*console\.log\(\s*"Evento WebSocket não tratado:",\s*mensagem\.tipo\s*\);/);
});
