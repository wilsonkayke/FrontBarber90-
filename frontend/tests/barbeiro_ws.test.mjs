// A-06: verificações estáticas do WebSocket do painel do barbeiro (node --test; sem dependências).
// Validação estática: não executa o React nem abre conexão.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const RAIZ = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const PAGINA = readFileSync(join(RAIZ, "frontend", "src", "app", "barbeiro", "page.jsx"), "utf8");
const INICIO = PAGINA.indexOf("// WEBSOCKET DO BARBEIRO");
const FIM = PAGINA.indexOf("}, []);", INICIO);
const BLOCO = PAGINA.slice(INICIO, FIM + "}, []);".length);

const EVENTOS_BARBEIRO = {
  novo_agendamento: ["buscarAtendimentos"],
  prazo_expirado: ["buscarAtendimentos"],
  cliente_desistiu: ["buscarAtendimentos"],
  cliente_chamado: ["buscarAtendimentos"],
  presenca_confirmada: ["buscarAtendimentos"],
  atendimento_finalizado: ["buscarAtendimentos", "buscarRelatorio"],
};

function arquivosPy(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? (e.name === "__pycache__" ? [] : arquivosPy(join(dir, e.name)))
      : e.name.endsWith(".py") ? [join(dir, e.name)] : []);
}

function corposDosCases(bloco) {
  const sw = bloco.slice(bloco.indexOf("switch (mensagem.tipo)"));
  const corpos = {};
  const re = /((?:\s*case\s+"[a-z_]+"\s*:\s*)+)([\s\S]*?)\bbreak;/g;
  let m;
  while ((m = re.exec(sw))) {
    for (const r of m[1].matchAll(/case\s+"([a-z_]+)"/g)) corpos[r[1]] = m[2];
  }
  return corpos;
}

test("bloco do WebSocket localizado", () => {
  assert.ok(INICIO > 0 && FIM > INICIO);
});

test("URL pelo helper da A-05 com NEXT_PUBLIC_API_URL original e endpoint /ws/barbeiro", () => {
  assert.match(PAGINA, /import \{ construirUrlWebSocket \} from "\.\.\/\.\.\/lib\/wsUrl";/);
  assert.match(BLOCO, /construirUrlWebSocket\(process\.env\.NEXT_PUBLIC_API_URL, "\/ws\/barbeiro", \{/);
  assert.match(BLOCO, /producao: process\.env\.NODE_ENV === "production"/);
  assert.match(BLOCO, /protocoloPagina: window\.location\.protocol/);
  assert.equal(/WS_URL|replace\(\/\^http\/|["'`]wss?:\/\//.test(PAGINA), false);
  assert.equal(/construirUrlWebSocket\(API_URL/.test(BLOCO), false);
});

test("configuracao invalida ou sem token: retorna antes de criar a conexao", () => {
  const guarda = BLOCO.indexOf("if (!destino.ok)");
  const semToken = BLOCO.indexOf("if (!obterToken())");
  const criacao = BLOCO.indexOf("criarConexaoReconectavel({");
  assert.ok(guarda > 0 && semToken > guarda && criacao > semToken);
  assert.match(BLOCO.slice(guarda, semToken), /console\.error\("[^"$`]+"\);\s*return;/);
  assert.equal(/new WebSocket\(/.test(BLOCO), false, "conexao so pelo modulo");
});

test("modulo de reconexao com dependencias reais do navegador e limpeza por parar()", () => {
  assert.match(PAGINA, /import \{ criarConexaoReconectavel \} from "\.\.\/\.\.\/lib\/wsReconectavel";/);
  assert.match(BLOCO, /url: destino\.url,/);
  assert.match(BLOCO, /obterToken,/);
  assert.match(BLOCO, /WebSocketImpl: WebSocket,/);
  assert.match(BLOCO, /agendar: \(funcao, atraso\) => setTimeout\(funcao, atraso\),/);
  assert.match(BLOCO, /cancelar: \(id\) => clearTimeout\(id\),/);
  assert.match(BLOCO, /return \(\) => \{\s*conexao\.parar\(\);\s*\};\s*\}, \[\]\);$/);
});

test("apos reconexao recarrega atendimentos e relatorio de forma independente", () => {
  assert.match(BLOCO, /aoReconectar: \(\) => Promise\.allSettled\(\[buscarAtendimentos\(\), buscarRelatorio\(\)\]\),/);
});

test("token nao aparece em URL nem em registros da pagina", () => {
  assert.equal(/console\.(log|warn|error)\([^;]*\btoken\b/i.test(BLOCO.replace('"Token do barbeiro não encontrado."', "")), false);
  assert.equal(/socket\.url|url:\s*socket/.test(BLOCO), false);
});

test("os seis eventos enviados ao barbeiro existem no backend", () => {
  const backend = arquivosPy(join(RAIZ, "backend", "app"))
    .map((p) => readFileSync(p, "utf8")).filter((t) => t.includes("enviar_para_barbeiro")).join("\n");
  for (const tipo of Object.keys(EVENTOS_BARBEIRO)) assert.ok(backend.includes(`"tipo": "${tipo}"`), tipo);
});

test("os seis eventos preservados com as chamadas de atualizacao", () => {
  const corpos = corposDosCases(BLOCO);
  for (const [tipo, chamadas] of Object.entries(EVENTOS_BARBEIRO)) {
    assert.ok(tipo in corpos, `case ausente: ${tipo}`);
    for (const f of chamadas) assert.match(corpos[tipo], new RegExp(`${f}\\(\\)`), `${tipo} -> ${f}`);
    const extras = ["buscarAtendimentos", "buscarRelatorio"].filter((f) => !chamadas.includes(f) && corpos[tipo].includes(f));
    assert.deepEqual(extras, [], tipo);
  }
  assert.match(BLOCO, /default:\s*console\.log\("Evento WebSocket não tratado:", mensagem\.tipo\);/);
});
