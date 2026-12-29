// INT01.4.1-B1, R1-B e R2: sessão entre abas, pedidos e WebSocket presos à geração da sessão (PC-01, PC-02, MO-04, RC-01 a RC-12).
// Executa o corpo real das páginas com React, rede, WebSocket e relógio simulados. Não é prova de navegador.
import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const API = "https://api.exemplo.test";
process.env.NEXT_PUBLIC_API_URL = API;
const ler = (arquivo) => readFileSync(join(SRC, arquivo), "utf8").replaceAll("\r\n", "\n");
const modulo = (arquivo) => import(pathToFileURL(join(SRC, arquivo)));
const sessaoLib = () => modulo("lib/sessao.js");
const auth = () => modulo("utils/authStorage.js");
// Formato dos registros. O antigo é o da versão publicada (e o da B1, usada para reproduzir os defeitos).
const NOVO = "encerrarGeracao" in (await auth());
const PONTEIRO = "barberflow_sessao_atual", REGISTRO = "barberflow_sessao:", CONVERTIDA = "barberflow_sessao_convertida";
const AVISO = "Sua sessão não é mais válida. Entre novamente.";

// ---------------------------------------------------------------- dados sintéticos
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString("base64url");
function pessoa(id, role, { exp = 4102444800, usuario = `Pessoa ${id}` } = {}) {
  const user = { id, email: `${id}@example.com`, usuario, role };
  return { user, role, token: `${b64({ alg: "HS256" })}.${b64({ id, email: user.email, role, exp })}.assinatura-${id}-${exp}` };
}
const ADMIN = pessoa("adm1", "admin"), BARB_A = pessoa("barA", "barbeiro"), BARB_B = pessoa("barB", "barbeiro");
const CLI_A = pessoa("cliA", "cliente", { usuario: "João" }), CLI_B = pessoa("cliB", "cliente");

// ---------------------------------------------------------------- navegador simulado
class Armazem {
  constructor() { this.dados = new Map(); this.aoOperar = () => {}; }
  getItem(c) { this.aoOperar("ler", c); return this.dados.has(c) ? this.dados.get(c) : null; }
  setItem(c, v) { this.aoOperar("gravar", c); this.dados.set(c, String(v)); }
  removeItem(c) { this.aoOperar("remover", c); this.dados.delete(c); }
  clear() { this.aoOperar("limpar"); this.dados.clear(); }
}
let geracoes = 0;
const observadores = [];
function mundo(inicial) {
  observadores.splice(0).forEach((parar) => parar());
  const m = { pedidos: [], sockets: [], rotas: [], alertas: [], efeitos: [], avisosAuth: 0, auto: null };
  const loja = m.loja = new Armazem(), dados = loja.dados;
  // Sessão vigente, lida direto dos registros, sem passar pelo código testado.
  m.sessao = () => {
    if (!NOVO) return dados.has("token") ? { token: dados.get("token"), user: dados.get("user"), role: dados.get("role") } : null;
    const texto = dados.has(PONTEIRO) ? dados.get(REGISTRO + dados.get(PONTEIRO)) : null;
    const r = texto && JSON.parse(texto);
    return r ? { token: r.token, user: JSON.stringify(r.usuario), role: r.usuario.role, geracao: r.geracao } : null;
  };
  m.inteira = (p) => { const s = m.sessao(); return Boolean(s) && s.token === p.token && s.user === JSON.stringify(p.user) && s.role === p.role; };
  m.registros = () => [...dados.keys()].filter((c) => c.startsWith(REGISTRO));
  // Gravam como outra aba: sem evento nesta aba.
  m.entrarAntigo = (p) => { dados.set("user", JSON.stringify(p.user)); dados.set("role", p.role); dados.set("token", p.token); };
  m.entrarNovo = (p) => { const g = `outra-aba-${++geracoes}`, anterior = dados.get(PONTEIRO);
    dados.set(REGISTRO + g, JSON.stringify({ geracao: g, token: p.token, usuario: p.user })); dados.set(PONTEIRO, g); dados.delete(REGISTRO + anterior); };
  m.entrar = NOVO ? m.entrarNovo : m.entrarAntigo;
  m.sairOutraAba = () => { ["token", "user", "role"].forEach((c) => dados.delete(c)); dados.delete(REGISTRO + dados.get(PONTEIRO)); };
  // Vista da sessão vigente com os nomes de campo usados pelos testes da B1.
  m.armazem = { dados, getItem: (c) => m.sessao()?.[c] ?? null };
  const janela = m.janela = new EventTarget();
  Object.assign(janela, { localStorage: loja, location: { protocol: "https:", search: "", get href() { return "https://app.exemplo.test/login"; }, set href(v) { m.rotas.push(v); } }, history: { replaceState() {} },
    google: { accounts: { id: { disableAutoSelect: () => m.efeitos.push("google") } } } });
  janela.addEventListener("barberflow:auth-changed", () => { m.avisosAuth += 1; });
  const documento = m.documento = new EventTarget();
  Object.assign(documento, { visibilityState: "visible", getElementById: () => null });
  Object.defineProperty(documento, "cookie", { set: (v) => m.efeitos.push(`cookie ${v.split("=")[0]}`) });
  m.storage = (key) => janela.dispatchEvent(Object.assign(new Event("storage"), { key, storageArea: loja }));

  let agora = 0, seq = 0; const timers = new Map();
  m.setTimeout = (f, ms) => { timers.set(++seq, { f, em: agora + ms, ms }); return seq; };
  m.clearTimeout = (id) => { timers.delete(id); };
  m.timers = () => [...timers.values()].map((t) => t.ms);
  m.avancar = async (ms) => {
    const alvo = agora + ms;
    for (;;) {
      const p = [...timers].filter(([, t]) => t.em <= alvo).sort((a, b) => a[1].em - b[1].em)[0];
      if (!p) break;
      timers.delete(p[0]); agora = p[1].em; p[1].f(); await folga();
    }
    agora = alvo;
  };

  m.fetch = (url, opcoes = {}) => new Promise((ok, falha) => {
    const cab = opcoes.headers || {};
    const p = { url: String(url).replace(API, ""), metodo: opcoes.method || "GET", token: (cab.Authorization || "").replace("Bearer ", "") || null, falhar: falha,
      responder: (status, corpo = {}) => ok(new Response(JSON.stringify(corpo), { status })) };
    m.pedidos.push(p);
    const r = m.auto?.(p);
    if (r === "rede") falha(new TypeError("rede")); else if (r) p.responder(...r);
  });
  m.WebSocket = class {
    static CONNECTING = 0; static OPEN = 1;
    constructor(url) { Object.assign(this, { url, readyState: 0, enviados: [], fechamentos: 0 }); m.sockets.push(this); }
    send(d) { this.enviados.push(JSON.parse(d)); }
    close() { this.fechamentos += 1; this.readyState = 3; }
    abrir() { this.readyState = 1; this.onopen?.({}); }
    mensagem(d) { this.onmessage?.({ data: JSON.stringify(d) }); }
    cair(code = 1006) { this.readyState = 3; this.onerror?.({}); this.onclose?.({ code }); }
  };
  m.router = { push: (r) => m.rotas.push(r), replace: (r) => m.rotas.push(r), refresh() {} };
  Object.assign(globalThis, { window: janela, localStorage: loja, sessionStorage: { clear: () => m.efeitos.push("sessionStorage") }, document: documento, fetch: m.fetch, WebSocket: m.WebSocket });
  if (inicial) m.entrar(inicial);
  return m;
}
async function folga() { for (let i = 0; i < 6; i++) await new Promise(setImmediate); }

// ---------------------------------------------------------------- execução das páginas
const TELAS = {
  admin: ["app/admin/page.jsx", "\n  if (!autorizado) return null", ["carregarDashboard"]],
  relatorio: ["app/admin/relatorio/page.jsx", "\n  return (\n    <AdminLayout>", []],
  barbeiro: ["app/barbeiro/page.jsx", "\n  return (\n    <LayoutBarber", ["handleChamar", "handleFinalizar", "handleConfirmarPresenca"], "function Barbeiro("],
  agenda: ["app/agenda/page.jsx", "\n  return (\n    <AgendaContent", ["nomeUser", "handleAgendar", "setData", "setBarbeiro", "setServico", "setHorarioSelecionado"]],
  historico: ["app/agenda/relatorio/page.jsx", "\n  if (loading)", ["nomeUsuario"]],
  fila: ["app/fila/page.jsx", "\n  if (!fila)", ["exit", "nomeUser"]],
  login: ["app/login/page.jsx", "\n  return (\n    <>", ["entrar"]],
  topoAdmin: ["components/admin/Topbar.jsx", "\n  return (", ["sair", "usuario"]],
  topoBarbeiro: ["components/barbeiro/Topbarbarber.jsx", "\n  return (", ["sair"], "export function"],
  layoutAgenda: ["app/agenda/layout.jsx", "\n  return (", ["sair", "nomeUser"], "function AgendaInterface"],
  layoutFila: ["app/fila/layout.jsx", "\n  return (", ["sair", "nomeUser"], "function FilaInterface"],
};
const AREA = { admin: "admin", relatorio: "admin", topoAdmin: "admin", barbeiro: "barbeiro", topoBarbeiro: "barbeiro", agenda: "agenda", historico: "agenda", layoutAgenda: "agenda", fila: "fila", layoutFila: "fila" };
const PROVEDOR = "components/AuthContext/AuthContext.jsx", GUARDA = "components/AuthContext/GuardaSessao.jsx";
// Expressão que o componente entrega de verdade ao seu contexto.
const valorDoContexto = (arquivo) => `valor: (${/<\w+\.Provider value=\{(.*)\}>/.exec(ler(arquivo))?.[1] ?? "null"})`;
async function provedor(m) {
  if (!m.provedor) { m.provedor = await executar(m, [PROVEDOR, "\n  return (", [valorDoContexto(PROVEDOR)]]); observadores.push(m.provedor.desmontar); }
  return m.provedor.renderizar();
}
async function montarGuarda(m, area) {
  const p = await provedor(m), g = await executar(m, [GUARDA, "\n  if (!mostrar)", ["mostrar", "destino", valorDoContexto(GUARDA)]], { props: { area }, useAuth: () => p.acoes.valor, usePathname: () => `/${area}` });
  g.atualizar = async () => { await p.renderizar(); return g.renderizar(); };
  return g;
}
// Monta a tela dentro da árvore da guarda. Sem guarda informada, a árvore nasce agora.
async function abrir(m, qual, guarda) {
  if (!AREA[qual]) return executar(m, TELAS[qual]);
  const propria = !m.provedor, g = guarda ?? await montarGuarda(m, AREA[qual]);
  if (!g.acoes.mostrar) return { mudancas: [], acoes: {}, desmontar() {}, async assentar() { return this; } };
  const fonte = /export (function useSessao\(\) \{[\s\S]*?\n\})/.exec(ler(GUARDA))?.[1];
  const useSessao = fonte && new Function("useContext", "SessaoContext", `return ${fonte}`)(() => g.acoes.valor);
  const prop = /return <Barbeiro sessao=\{(.*)\} \/>;/.exec(ler(TELAS[qual][0]))?.[1];
  const t = await executar(m, TELAS[qual], { useSessao, props: prop ? { sessao: new Function("useSessao", `return ${prop}`)(useSessao) } : {} });
  // Página aberta só por esta tela: fechá-la derruba também a guarda e o provedor.
  const desmontar = t.desmontar;
  t.desmontar = () => { desmontar(); if (propria) { g.desmontar(); m.provedor?.desmontar(); m.provedor = undefined; } };
  return t;
}
async function executar(m, [arquivo, corte, saidas, marco = "export default function"], { props = {}, ...contexto } = {}) {
  const codigo = ler(arquivo), deps = {};
  for (const [, lista, origem] of codigo.matchAll(/^import \{([^}]*)\} from "(\.[^"]*\/(?:lib|utils)\/[^"]*)";$/gm)) {
    const mod = await import(pathToFileURL(resolve(join(SRC, arquivo), "..", origem.endsWith(".js") ? origem : `${origem}.js`)));
    for (const n of lista.split(",").map((x) => x.trim()).filter(Boolean)) deps[n] = mod[n];
  }
  const inicio = codigo.indexOf(marco), fim = codigo.indexOf(corte, inicio);
  assert.ok(inicio >= 0 && fim > inicio, `corte não localizado em ${arquivo}`);
  const corpo = codigo.slice(inicio, fim).replace(/^(export (default )?)?function/, "return function");
  const nomes = [...corpo.matchAll(/const \[(\w+)(?:, \w+)?\] = useState\(/g)].map((x) => x[1]);
  const vagas = []; let i = 0, sujo = true, efeitos = [], montada = true, saida;
  const mudancas = [];
  const amb = {
    ...deps, ...contexto, API_URL: API, servicos: [], horariosFixos: ["10:00"],
    useState: (ini) => { const k = i++; vagas[k] ??= { v: typeof ini === "function" ? ini() : ini }; const s = vagas[k];
      return [s.v, (n) => { if (!montada) return; s.v = typeof n === "function" ? n(s.v) : n; mudancas.push(nomes[estados.indexOf(k)]); sujo = true; }]; },
    useRef: (v) => (vagas[i] ??= { current: v }, vagas[i++]),
    useEffect: (f, d) => { const k = i++; efeitos.push({ k, f, d }); },
    useRouter: () => m.router, setTimeout: m.setTimeout, clearTimeout: m.clearTimeout, setInterval: () => 0, clearInterval() {},
    alert: (t) => m.alertas.push(t), console: { log() {}, warn() {}, error() {} },
  };
  const estados = [];
  const useStateBase = amb.useState; amb.useState = (ini) => { if (!estados.includes(i)) estados.push(i); return useStateBase(ini); };
  const componente = new Function(...Object.keys(amb), `${corpo}\n  return { ${saidas.join(", ")} };\n}`)(...Object.values(amb));
  const t = {
    mudancas, estado: (n) => vagas[estados[nomes.indexOf(n)]].v,
    get acoes() { return saida; },
    async assentar() {
      for (let v = 0; v < 8; v++) {
        if (sujo && montada) {
          sujo = false; i = 0; efeitos = []; saida = componente(props);
          for (const { k, f, d } of efeitos) {
            const ant = vagas[k];
            if (ant && d && ant.d.length === d.length && d.every((x, j) => Object.is(x, ant.d[j]))) continue;
            ant?.limpar?.(); vagas[k] = { d: d || [], limpar: f() };
          }
        }
        await folga();
      }
      return t;
    },
    renderizar() { sujo = true; return t.assentar(); },
    desmontar() { montada = false; for (const v of vagas) v?.limpar?.(); },
  };
  return t.assentar();
}
const RESPOSTAS = {
  "/agendamentos/admin/dashboard": { fila: 1 }, "/barbeiros/barbeiro/dashboard": { agendamentos: [] },
  "/agendamentos/meu-agendamento": { agendamento: null }, "/agendamentos/notificacao-pendente": { notificacao: null },
  "/barbeiros/": [], "/fila": [], "/clientes/meu-historico": { total: 1 },
};
const tudoOk = (p) => [200, RESPOSTAS[p.url.split("?")[0]] ?? (p.url.includes("relatorio-atendimentos") ? { relatorio: [], faturamentoHoje: 1 } : p.url.includes("/horarios") ? [] : {})];
const AREAS = [["admin", ADMIN], ["relatorio", ADMIN], ["barbeiro", BARB_A], ["agenda", CLI_A], ["historico", CLI_A], ["fila", CLI_A]];
const COM_WS = [["admin", ADMIN, pessoa("adm2", "admin"), "novo_agendamento"], ["barbeiro", BARB_A, BARB_B, "novo_agendamento"], ["fila", CLI_A, CLI_B, "fila_atualizada"]];
async function prontaParaAgendar(m) {
  const t = await abrir(m, "agenda");
  t.acoes.setData("2030-01-02"); t.acoes.setBarbeiro("b1"); t.acoes.setServico("1"); await t.assentar();
  t.acoes.setHorarioSelecionado("10:00"); return t.assentar();
}

async function observador(m) {
  const { observarSessao } = await sessaoLib();
  const estados = [];
  const parar = observarSessao({ janela: m.janela, documento: m.documento, agendar: m.setTimeout, cancelar: m.clearTimeout, aoMudar: (s) => estados.push(s) });
  observadores.push(parar); await provedor(m);
  return { estados, parar, get atual() { return estados.at(-1); } };
}

// Executa acao inserindo outra() antes de cada operação de armazenamento, uma posição por vez.
async function intercalar(preparar, acao, outra, verificar) {
  for (let k = 1; ; k++) {
    const m = await preparar(); let n = 0, feito = false;
    m.loja.aoOperar = () => { if (++n === k) { m.loja.aoOperar = () => {}; feito = true; outra(m); } };
    await acao(m); m.loja.aoOperar = () => {};
    if (!feito) { assert.ok(k > 1, "nenhuma operação de armazenamento"); return; }
    await verificar(m, `posição ${k}`);
  }
}
// Espera limitada: uma promessa que nunca termina vira falha, não travamento da suíte.
const comPrazo = (promessa) => { let t; return Promise.race([promessa, new Promise((_, r) => { t = globalThis.setTimeout(() => r(new Error("operação nunca terminou")), 500); })]).finally(() => clearTimeout(t)); };
const recusar401 = async (m) => { m.pedidos[0].responder(401); await folga(); };
const encerrar = async (s) => (NOVO ? s.encerrar() : (await auth()).limparSessao());

// ================================================================ LS: sessão
test("LS-01 logout em outra aba vira sem sessao", async () => {
  const m = mundo(CLI_A), o = await observador(m);
  assert.equal(o.atual.estado, "ativa");
  const g = o.atual.geracao; m.sairOutraAba(); m.storage("token");
  assert.equal(o.atual.estado, "ausente");
  assert.notEqual(o.atual.geracao, g);
  assert.equal(o.atual.usuario, null);
});

test("LS-02 troca de usuario muda geracao e perfil", async () => {
  const m = mundo(ADMIN), o = await observador(m), g = o.atual.geracao;
  m.entrar(CLI_B); m.storage(null);
  assert.deepEqual([o.atual.estado, o.atual.perfil, o.atual.usuario.id], ["ativa", "cliente", "cliB"]);
  assert.notEqual(o.atual.geracao, g);
  assert.equal(o.atual.geracao, m.sessao().geracao, "geração do registro");
  assert.equal(JSON.stringify(o.estados).includes(CLI_B.token), false, "token fora do estado da interface");
});

test("LS-03 evento irrelevante nao muda nada", async () => {
  const m = mundo(CLI_A), o = await observador(m), n = o.estados.length;
  m.armazem.dados.set("barberflow_last_login", "email"); m.storage("barberflow_last_login"); m.storage("token");
  assert.equal(o.estados.length, n);
});

test("LS-04 gravacao da sessao: a anterior fica inteira ate a nova valer, mesmo com falha", async () => {
  const login = (p) => (p.url === "/auth/login" ? [200, { access_token: CLI_B.token, user: CLI_B.user }] : tudoOk(p));
  let escritas = 0;
  {
    const m = mundo(ADMIN); m.auto = login; const t = await abrir(m, "login");
    m.loja.aoOperar = (op) => { if (op === "gravar") escritas += 1; assert.ok(m.inteira(ADMIN) || m.inteira(CLI_B), "estado intermediário visível"); };
    await t.acoes.entrar(); m.loja.aoOperar = () => {};
    assert.ok(m.inteira(CLI_B));
  }
  assert.ok(escritas >= 2);
  for (let parada = 1; parada <= 2; parada++) {
    const m = mundo(ADMIN); m.auto = login; const t = await abrir(m, "login"); let n = 0;
    m.loja.aoOperar = (op) => { if (op === "gravar" && ++n === parada) throw new Error("cota"); };
    await t.acoes.entrar(); m.loja.aoOperar = () => {}; await t.assentar();
    assert.ok(m.inteira(ADMIN), `falha na escrita ${parada}`);
    assert.equal(t.estado("entrando"), false);
  }
});

test("LS-05 leitura inicial distinta de sem sessao", async () => {
  const { SESSAO_INICIAL, decidirGuarda } = await sessaoLib(); mundo();
  assert.equal(SESSAO_INICIAL.estado, "determinando");
  assert.deepEqual(decidirGuarda("admin", SESSAO_INICIAL), { mostrar: false, destino: null });
  assert.equal(decidirGuarda("admin", { estado: "ausente" }).destino, "/login");
});

test("LS-06 relida ao voltar pelo historico ou para a aba", async () => {
  for (const [alvo, tipo] of [["janela", "pageshow"], ["documento", "visibilitychange"]]) {
    const m = mundo(CLI_A), o = await observador(m);
    m.sairOutraAba(); m[alvo].dispatchEvent(new Event(tipo));
    assert.equal(o.atual.estado, "ausente", tipo);
    o.parar(); m.entrar(CLI_B); const n = o.estados.length; m[alvo].dispatchEvent(new Event(tipo));
    assert.equal(o.estados.length, n, "sem ouvintes depois de parar");
  }
});

test("LS-07 guarda nas quatro areas e rotas filhas, por perfil; publicas livres", async () => {
  const { decidirGuarda } = await sessaoLib();
  const paginas = readdirSync(join(SRC, "app"), { recursive: true }).map((p) => p.replaceAll("\\", "/")).filter((p) => /(^|\/)page\.jsx?$/.test(p));
  const areaDe = (p) => { const partes = p.split("/").slice(0, -1);
    for (let n = partes.length; n >= 0; n--) { const l = join("app", ...partes.slice(0, n), "layout.jsx"); const a = existsSync(join(SRC, l)) && /<GuardaSessao area="(\w+)">/.exec(ler(l)); if (a) return a[1]; } return null; };
  const guardadas = Object.fromEntries(paginas.map((p) => [p, areaDe(p)]));
  for (const p of ["admin/page.jsx", "admin/relatorio/page.jsx", "admin/funbarber/page.jsx", "barbeiro/page.jsx", "agenda/page.jsx", "agenda/relatorio/page.jsx", "fila/page.jsx"]) assert.equal(guardadas[p], p.split("/")[0], p);
  for (const p of ["page.jsx", "login/page.jsx", "cadastro/page.jsx", "forgot-password/page.jsx", "reset-password/page.jsx", "cortes/page.js", "usuarioTeste/page.jsx"]) assert.equal(guardadas[p], null, p);
  assert.equal(paginas.length, 14, "rota nova: classificar como protegida ou pública");
  const guarda = ler("components/AuthContext/GuardaSessao.jsx");
  assert.match(guarda, /if \(!mostrar\) return null;/);
  assert.match(guarda, /<Fragment key=\{sessao\.geracao\}>/);
  const inicio = { admin: "/admin", barbeiro: "/barbeiro", cliente: "/agenda" };
  for (const [area, dono] of [["admin", "admin"], ["barbeiro", "barbeiro"], ["agenda", "cliente"], ["fila", "cliente"]])
    for (const perfil of Object.keys(inicio))
      assert.deepEqual(decidirGuarda(area, { estado: "ativa", perfil }), perfil === dono ? { mostrar: true, destino: null } : { mostrar: false, destino: inicio[perfil] }, `${perfil} em ${area}`);
});

test("LS-08 registros ausentes, incompletos, invalidos ou inconsistentes", async () => {
  const { lerSessao } = await sessaoLib();
  const caso = (p, muda) => { const m = mundo(p); muda(m.loja.dados, REGISTRO + m.loja.dados.get(PONTEIRO)); return lerSessao().estado; };
  const registro = (p, extra = {}) => JSON.stringify({ geracao: "g", token: p.token, usuario: p.user, ...extra });
  assert.equal(caso(null, () => {}), "ausente");
  assert.equal(caso(CLI_A, () => {}), "ativa");
  const gerente = pessoa("z", "gerente"), herdado = pessoa("z", "constructor");
  const ruins = { "registro ausente": (d, c) => d.delete(c), "registro ilegivel": (d, c) => d.set(c, "{"), "registro nulo": (d, c) => d.set(c, "null"),
    "ponteiro ausente": (d) => d.delete(PONTEIRO), "ponteiro para outra geracao": (d) => d.set(PONTEIRO, "inexistente"), "geracao divergente": (d, c) => d.set(c, registro(CLI_A, { geracao: "outra" })),
    ...Object.fromEntries(Object.entries({ "token ilegivel": { token: "abc" }, "token sem identidade": { token: `x.${b64({ exp: 1 })}.y` }, "token com conteudo invalido": { token: "x.%%%.y" }, "sem usuario": { usuario: null },
      "usuario de outra pessoa": { usuario: CLI_B.user }, "perfil forjado": { usuario: { ...CLI_A.user, role: "admin" } }, "perfil desconhecido": { token: gerente.token, usuario: gerente.user }, "perfil herdado": { token: herdado.token, usuario: herdado.user } })
      .map(([nome, extra]) => [nome, (d) => { d.set(PONTEIRO, "g"); d.set(`${REGISTRO}g`, registro(CLI_A, extra)); }])) };
  for (const [nome, muda] of Object.entries(ruins)) assert.equal(caso(CLI_A, muda), "ausente", nome);
});

// ================================================================ LH: pedidos
test("LH-01 acao da tela antiga nao sai com o token de outra sessao", async () => {
  {
    const m = mundo(CLI_A); m.auto = tudoOk; const t = await abrir(m, "fila"), n = m.pedidos.length;
    m.entrar(CLI_B); t.acoes.exit(); await t.assentar();
    assert.deepEqual(m.pedidos.slice(n).map((p) => p.metodo), [], "Sair da fila enviado");
  }
  const m = mundo(CLI_A); m.auto = tudoOk; const t = await prontaParaAgendar(m), n = m.pedidos.length;
  m.entrar(CLI_B); t.acoes.handleAgendar({ preventDefault() {} }); await t.assentar();
  assert.deepEqual(m.pedidos.slice(n).map((p) => p.metodo), [], "agendamento enviado");
});

test("LH-02 401 da sessao atual encerra a sessao", async () => {
  for (const [qual, p] of AREAS) {
    const m = mundo(p); m.auto = (x) => (x.token ? [401, { detail: "Token inválido" }] : tudoOk(x));
    await abrir(m, qual);
    assert.deepEqual(["token", "user", "role"].map((c) => m.armazem.getItem(c)), [null, null, null], qual);
    assert.equal(m.avisosAuth >= 1, true, `${qual}: interface avisada`);
  }
});

test("LH-03 401 de sessao anterior nao apaga a atual", async () => {
  const preparar = async () => {
    const m = mundo(); m.auto = (p) => (p.url === "/auth/login" ? [200, { access_token: CLI_A.token, user: CLI_A.user }] : null);
    m.tela = await abrir(m, "login"); m.tela.acoes.entrar(); await m.tela.assentar();
    m.pos = m.pedidos.at(-1); assert.equal(m.pos.url, "/agendamentos/meu-agendamento"); return m;
  };
  const conferir = (m, quando) => {
    assert.ok(m.inteira(CLI_B), quando);
    assert.deepEqual([m.rotas, m.alertas], [[], []], quando);
    assert.equal(m.tela.estado("entrando"), false, "formulário liberado");
  };
  const m = await preparar(); m.entrar(CLI_B); m.pos.responder(401); await m.tela.assentar(); conferir(m, "antes da resposta");
  await intercalar(preparar, async (x) => { x.pos.responder(401); await x.tela.assentar(); }, (x) => x.entrar(CLI_B), conferir);
});

test("LH-04 403 preserva a sessao", async () => {
  const m = mundo(); m.auto = (p) => (p.url === "/auth/login" ? [200, { access_token: CLI_A.token, user: CLI_A.user }] : [403, { detail: "Sem permissão" }]);
  const t = await abrir(m, "login"); t.acoes.entrar(); await t.assentar();
  assert.equal(m.armazem.getItem("token"), CLI_A.token);
  assert.deepEqual(m.rotas, []);
  const b = mundo(BARB_A); b.auto = () => [403, { detail: "Acesso permitido apenas para barbeiros" }];
  const tb = await abrir(b, "barbeiro");
  assert.equal(b.armazem.getItem("token"), BARB_A.token);
  assert.equal(tb.estado("erro"), "Acesso permitido apenas para barbeiros");
});

test("LH-05 500, 503 e falha de rede preservam a sessao", async () => {
  for (const r of [[500, {}], [503, {}], "rede"]) for (const [qual, p] of AREAS) {
    const m = mundo(p); m.auto = () => r; await abrir(m, qual);
    assert.ok(m.pedidos.length > 0, qual);
    assert.equal(m.armazem.getItem("token"), p.token, `${qual} ${r}`);
    assert.deepEqual(m.rotas, [], qual);
  }
});

const PUBLICAS = ["/auth/login", "/auth/google", "/clientes/`", "/auth/forgot-password", "/auth/reset-password", "/agendamentos/horarios?"];
function chamadas() {
  return readdirSync(SRC, { recursive: true }).map((p) => join(SRC, p)).filter((p) => /\.jsx?$/.test(p) && !p.endsWith(join("lib", "sessao.js"))).flatMap((p) => {
    const codigo = readFileSync(p, "utf8");
    return [...codigo.matchAll(/([\w.]*)\bfetch\(\s*([^\n]*)/g)].map((x) => ({ onde: `${relative(SRC, p)}`, forma: `${x[1]}fetch`, alvo: x[2], trecho: codigo.slice(x.index, x.index + 400) }));
  });
}
const publica = (c) => PUBLICAS.some((u) => c.alvo.includes(u));

test("LH-06 rotas publicas sem credencial de sessao", () => {
  const p = chamadas().filter(publica);
  assert.deepEqual(PUBLICAS.filter((u) => !p.some((c) => c.alvo.includes(u))), []);
  for (const c of p) { assert.equal(c.forma, "fetch", c.alvo); assert.equal(/Authorization/.test(c.trecho.split(");")[0]), false, c.alvo); }
});

test("LH-07 todo consumidor autenticado usa a sessao da tela", (t) => {
  const privadas = chamadas().filter((c) => !publica(c));
  t.diagnostic(`consumidores autenticados: ${privadas.length}`);
  assert.ok(privadas.length > 0);
  assert.deepEqual(privadas.filter((c) => !/^sessao\w*\.fetch$/.test(c.forma)).map((c) => `${c.onde}: ${c.alvo}`), []);
  assert.ok(privadas.some((c) => c.onde.includes("login")), "pós-login coberto");
  const comBearer = readdirSync(SRC, { recursive: true }).filter((p) => /\.jsx?$/.test(p) && readFileSync(join(SRC, p), "utf8").includes("Bearer "));
  assert.deepEqual(comBearer, [join("lib", "sessao.js")]);
});

test("LH-08 varios 401 simultaneos encerram uma unica vez", async () => {
  const { capturarSessao } = await sessaoLib(), m = mundo(BARB_A), chave = REGISTRO + m.sessao().geracao, s = capturarSessao();
  const fins = Promise.allSettled([1, 2, 3].map((i) => s.fetch(`${API}/x${i}`))); await folga();
  let encerramentos = 0; m.loja.aoOperar = (op, c) => { if (op === "remover" && c === chave && m.loja.dados.has(c)) encerramentos += 1; };
  m.pedidos.forEach((p) => p.responder(401));
  assert.deepEqual((await comPrazo(fins)).map((f) => f.reason?.name), Array(3).fill("SessaoObsoletaError"));
  assert.deepEqual([m.pedidos.length, encerramentos, m.sessao()], [3, 1, null]);
});

// ================================================================ LX: requisitos acrescentados
// Único efeito permitido a uma tela obsoleta: liberar o próprio indicador de carregamento.
const CARREGAMENTO = ["loading", "carregando"];

test("LX-01 200 atrasado nao altera a tela apos troca de sessao", async () => {
  for (const [qual, p] of [["admin", ADMIN], ["relatorio", ADMIN], ["barbeiro", BARB_A], ["fila", CLI_A], ["historico", CLI_A]]) {
    const m = mundo(p), t = await abrir(m, qual), n = t.mudancas.length;
    assert.ok(m.pedidos.length > 0, qual);
    m.entrar(pessoa("outro", p.role)); m.pedidos.forEach((x) => x.responder(...tudoOk(x))); await t.assentar();
    assert.deepEqual(t.mudancas.slice(n).filter((x) => !CARREGAMENTO.includes(x)), [], qual);
    assert.deepEqual(m.rotas, [], qual);
  }
  // Troca durante a leitura do corpo, depois dos cabeçalhos.
  const m = mundo(ADMIN); let liberar;
  globalThis.fetch = async () => ({ ok: true, status: 200, json: () => new Promise((r) => { liberar = () => r({ relatorio: [] }); }) });
  const t = await abrir(m, "relatorio"), n = t.mudancas.length;
  m.entrar(CLI_B); liberar(); await t.assentar();
  assert.deepEqual(t.mudancas.slice(n).filter((x) => !CARREGAMENTO.includes(x)), []);
});

test("LX-02 erro atrasado nao altera a tela", async () => {
  for (const [qual, p] of [["relatorio", ADMIN], ["barbeiro", BARB_A]]) for (const r of [500, 403, 401, "rede"]) {
    const m = mundo(p), t = await abrir(m, qual), n = t.mudancas.length, outro = pessoa("outro", p.role);
    m.entrar(outro); m.pedidos.forEach((x) => (r === "rede" ? x.falhar(new TypeError("rede")) : x.responder(r, { detail: "x" }))); await t.assentar();
    assert.deepEqual(t.mudancas.slice(n).filter((x) => !CARREGAMENTO.includes(x)), [], `${qual} ${r}`);
    assert.equal(m.armazem.getItem("token"), outro.token);
  }
});

test("LX-03 navegacao pendente de sessao ou tela encerrada nao dispara", async () => {
  for (const fim of ["troca", "desmontagem"]) {
    const m = mundo(CLI_A); m.auto = tudoOk; const t = await prontaParaAgendar(m);
    t.acoes.handleAgendar({ preventDefault() {} }); await t.assentar();
    assert.equal(t.estado("msgSucesso"), "Agendamento realizado com sucesso!");
    if (fim === "troca") m.entrar(CLI_B); else t.desmontar();
    await m.avancar(5000);
    assert.deepEqual(m.rotas, [], fim);
  }
  const m = mundo(CLI_A); m.auto = (p) => (p.metodo === "DELETE" ? null : tudoOk(p)); const t = await abrir(m, "fila");
  t.acoes.exit(); await t.assentar(); m.entrar(CLI_B); m.pedidos.at(-1).responder(200); await t.assentar();
  assert.deepEqual(m.rotas, [], "saída da fila");
});

test("LX-04 troca antes do evento storage: nada enviado e guarda avisada", async () => {
  const m = mundo(BARB_A); m.auto = tudoOk; const t = await abrir(m, "barbeiro"), n = m.pedidos.length;
  m.entrar(BARB_B); m.avisosAuth = 0;
  t.acoes.handleChamar(); t.acoes.handleFinalizar({ _id: "1" }); t.acoes.handleConfirmarPresenca({ _id: "1" }); await t.assentar();
  assert.equal(m.pedidos.length, n);
  assert.ok(m.avisosAuth > 0);
});

test("LX-05 reconexao da sessao anterior nao ocorre", async () => {
  for (const [qual, a, b] of COM_WS) for (const troca of ["antes da queda", "com reconexao pendente", "logout", "antes da abertura", "JWT identico"]) {
    const m = mundo(a); m.auto = tudoOk; const t = await abrir(m, qual); assert.equal(m.sockets.length, 1, qual);
    const s = m.sockets[0]; const mudar = () => (troca === "logout" ? m.sairOutraAba() : m.entrar(troca === "JWT identico" ? a : b));
    if (troca === "antes da abertura") { mudar(); s.abrir(); assert.deepEqual(s.enviados, [], `${qual}: credencial enviada`); }
    else { s.abrir(); if (troca === "com reconexao pendente") { s.cair(); mudar(); } else { mudar(); s.cair(); } }
    await m.avancar(120000); await t.assentar();
    assert.equal(m.sockets.length, 1, `${qual}, ${troca}`);
    assert.deepEqual(m.timers(), [], `${qual}, ${troca}: temporizador restante`);
  }
});

test("LX-06 mensagem em socket obsoleto e ignorada, fecha o socket e avisa a guarda", async () => {
  for (const [qual, a, b, tipo] of COM_WS) for (const nova of [b, a]) {
    const m = mundo(a); m.auto = tudoOk; const t = await abrir(m, qual); m.sockets[0].abrir(); await t.assentar();
    m.entrar(nova); m.avisosAuth = 0; const n = m.pedidos.length, k = t.mudancas.length;
    m.sockets[0].mensagem({ tipo }); await t.assentar();
    assert.deepEqual([m.pedidos.length - n, t.mudancas.length - k, m.sockets[0].fechamentos], [0, 0, 1], qual);
    assert.ok(m.avisosAuth > 0, `${qual}: guarda avisada`);
  }
});

test("LX-07 logout e novo login: geracao nova e operacao antiga encerrada", async () => {
  const { capturarSessao } = await sessaoLib(), { salvarSessao } = await auth();
  const m = mundo(CLI_A), o = await observador(m), antiga = capturarSessao(), g = o.atual.geracao;
  const fim = antiga.fetch(`${API}/x`).then(() => "efeito", (e) => e.name); await folga();
  await encerrar(antiga); assert.equal(o.atual.estado, "ausente");
  salvarSessao(CLI_A.token, CLI_A.user);
  assert.deepEqual([o.atual.estado, o.atual.geracao !== g], ["ativa", true], "mesma pessoa e mesmo JWT, sessão nova");
  m.pedidos[0].responder(200);
  assert.equal(await comPrazo(fim), "SessaoObsoletaError");
  assert.deepEqual([antiga.atual(), capturarSessao().atual()], [false, true]);
});

test("LX-08 operacao legitima da nova sessao continua funcionando", async () => {
  {
    const m = mundo(BARB_A); m.auto = tudoOk; (await abrir(m, "barbeiro")).desmontar(); m.entrar(BARB_B);
    const t = await abrir(m, "barbeiro"), n = m.pedidos.length; t.acoes.handleChamar(); await t.assentar();
    assert.deepEqual(m.pedidos.slice(n).map((p) => [p.metodo, p.url, p.token]), [["POST", "/barbeiros/barbeiro/chamar", BARB_B.token], ["GET", "/barbeiros/barbeiro/dashboard", BARB_B.token]]);
  }
  {
    const m = mundo(CLI_A); m.auto = tudoOk; (await abrir(m, "fila")).desmontar(); m.entrar(CLI_B);
    const t = await abrir(m, "fila"); t.acoes.exit(); await t.assentar();
    assert.deepEqual([m.pedidos.at(-1).metodo, m.pedidos.at(-1).token, m.rotas.at(-1)], ["DELETE", CLI_B.token, "/agenda"]);
  }
  const m = mundo(CLI_B); m.auto = tudoOk; const t = await prontaParaAgendar(m);
  t.acoes.handleAgendar({ preventDefault() {} }); await t.assentar(); await m.avancar(2000);
  const post = m.pedidos.filter((p) => p.metodo === "POST");
  assert.deepEqual([post.length, post[0].token, m.rotas], [1, CLI_B.token, ["/fila"]]);
});

test("LX-09 aviso so por recusa da autenticacao, com texto neutro", async () => {
  const { salvarSessao } = await auth(), { capturarSessao } = await sessaoLib();
  const aviso = async (m) => { m.auto = null; return (await abrir(m, "login")).estado("msgErro"); };
  const recusar = async (p, status = 401) => { const m = mundo(p); m.auto = () => [status, {}]; await abrir(m, "barbeiro"); return m; };
  const m = await recusar(BARB_A);
  assert.equal(await aviso(m), AVISO);
  assert.equal([...m.loja.dados.values()].some((v) => v.includes(BARB_A.token)), false, "nenhum token restante");
  assert.equal(await aviso(await recusar(pessoa("barA", "barbeiro", { exp: 1000 }))), AVISO, "sem inferir expiração pelo relógio");
  for (const status of [403, 500, 503]) assert.equal(await aviso(await recusar(BARB_A, status)), "", String(status));
  assert.equal(await aviso(mundo()), "", "nunca houve sessão");
  const s = mundo(BARB_A); await encerrar(capturarSessao()); assert.equal(await aviso(s), "", "logout voluntário");
  const v = await recusar(BARB_A); salvarSessao(BARB_B.token, BARB_B.user); assert.equal(await aviso(v), "", "troca de usuário");
  await encerrar(capturarSessao()); assert.equal(await aviso(v), "", "aviso não sobrevive a um novo login");
});

test("LX-10 reconexao legitima, espera crescente e 1008 terminal", async () => {
  for (const [qual, a] of COM_WS) {
    const m = mundo(a); m.auto = tudoOk; const t = await abrir(m, qual); m.sockets[0].abrir(); m.sockets[0].cair();
    const primeira = m.timers()[0]; assert.ok(primeira >= 800 && primeira <= 1200, `${qual}: ${primeira}`);
    await m.avancar(1200); assert.equal(m.sockets.length, 2, qual); m.sockets[1].cair();
    const segunda = m.timers()[0]; assert.ok(segunda >= 1600 && segunda <= 2400, `${qual}: ${segunda}`);
    await m.avancar(2400); const n = m.pedidos.length; m.sockets[2].abrir(); await t.assentar();
    assert.deepEqual(m.sockets[2].enviados, [{ token: a.token }]); assert.ok(m.pedidos.length > n, `${qual}: recarga`);
    m.sockets[2].cair(1008); await m.avancar(120000);
    assert.equal(m.sockets.length, 3, `${qual}: 1008`); assert.equal(m.armazem.getItem("token"), a.token, "1008 não encerra a sessão");
  }
});

// ================================================================ RS: revisão complementar (R1-B)
// Credenciais do formato publicado: coerentes e incoerentes.
const ANTIGAS = [["convencional", CLI_A], ["Google sem role", CLI_A, (d) => d.delete("role")], ["admin", ADMIN], ["barbeiro", BARB_A], ["user ausente", CLI_A, (d) => d.delete("user")], ["user invalido", CLI_A, (d) => d.set("user", "{")],
  ["outra pessoa", CLI_A, (d) => d.set("user", JSON.stringify(CLI_B.user))], ["role forjado", CLI_A, (d) => d.set("role", "admin")], ["token ilegivel", CLI_A, (d) => d.set("token", "abc")]];
const ADMIN_2 = pessoa("adm2", "admin");
const BOTOES_SAIR = [["topoAdmin", ADMIN, ADMIN_2], ["topoBarbeiro", BARB_A, BARB_B], ["layoutAgenda", CLI_A, CLI_B], ["layoutFila", CLI_A, CLI_B]];

test("RS-01 Sair de tela obsoleta nao encerra a sessao nova nem toca no navegador", async () => {
  for (const [qual, a, b] of BOTOES_SAIR) {
    const m = mundo(a), t = await abrir(m, qual);
    m.entrar(b); m.avisosAuth = 0; t.acoes.sair();
    assert.ok(m.inteira(b), `${qual}: sessão nova`);
    assert.deepEqual([m.efeitos, m.rotas, m.avisosAuth > 0], [[], [], true], qual);
    const l = mundo(b), u = await abrir(l, qual); u.acoes.sair();
    assert.equal(l.sessao(), null, `${qual}: logout legítimo`);
    assert.deepEqual([l.efeitos, l.rotas], [[], []], `${qual}: só a guarda encaminha`);
    assert.equal((await montarGuarda(l, AREA[qual])).acoes.destino, "/login", qual); assert.deepEqual(l.rotas, ["/login"], qual);
  }
});

test("RS-02 JWT identico em duas autenticacoes: geracoes distintas", async () => {
  const { capturarSessao } = await sessaoLib(), { salvarSessao } = await auth(), m = mundo(); m.auto = tudoOk;
  salvarSessao(BARB_A.token, BARB_A.user);
  const antiga = capturarSessao(), t = await abrir(m, "barbeiro"), topo = await abrir(m, "topoBarbeiro"); m.sockets[0].abrir(); await t.assentar();
  salvarSessao(BARB_A.token, BARB_A.user);
  assert.deepEqual([antiga.atual(), capturarSessao().atual()], [false, true]);
  const n = m.pedidos.length; t.acoes.handleChamar(); m.sockets[0].mensagem({ tipo: "novo_agendamento" }); topo.acoes.sair(); await t.assentar();
  assert.equal(m.pedidos.length, n, "pedido antigo");
  assert.ok(m.inteira(BARB_A), "sessão nova mantida");
});

const comPedidoPendente = (entrada) => async () => {
  const m = mundo(CLI_A); if (entrada === "com residuo antigo") m.entrarAntigo(CLI_A);
  const { capturarSessao } = await sessaoLib(); m.s = capturarSessao(); m.fim = m.s.fetch(`${API}/x`).catch((e) => e.name); await folga(); return m;
};

test("RS-03 401 de A nunca atinge o login de B, em qualquer ordem", async () => {
  const { salvarSessao } = await auth();
  for (const entrada of ["nova", "com residuo antigo"]) await intercalar(comPedidoPendente(entrada), recusar401, () => salvarSessao(CLI_B.token, CLI_B.user), (m, k) => assert.ok(m.inteira(CLI_B), `${entrada}, ${k}`));
});

test("RS-04 dois logins intercalados deixam uma sessao inteira", async () => {
  const { salvarSessao } = await auth(), entrar = (p) => salvarSessao(p.token, p.user);
  await intercalar(() => mundo(CLI_A), () => { entrar(BARB_A); }, () => entrar(CLI_B), (m, k) => assert.ok(m.inteira(BARB_A) || m.inteira(CLI_B), k));
});

test("RS-05 Sair de A intercalado com login de B mantem B", async () => {
  const { salvarSessao } = await auth();
  for (const entrada of ["nova", "com residuo antigo"]) await intercalar(comPedidoPendente(entrada), (m) => encerrar(m.s), () => salvarSessao(CLI_B.token, CLI_B.user), (m, k) => assert.ok(m.inteira(CLI_B), `${entrada}, ${k}`));
});

test("RS-06 identidade exibida e sempre a da geracao em exibicao", async () => {
  for (const [qual, saida, a, b] of [["layoutAgenda", "nomeUser", CLI_A, CLI_B], ["agenda", "nomeUser", CLI_A, CLI_B], ["layoutFila", "nomeUser", CLI_A, CLI_B], ["fila", "nomeUser", CLI_A, CLI_B], ["historico", "nomeUsuario", CLI_A, CLI_B], ["topoAdmin", "usuario", ADMIN, ADMIN_2]]) {
    const m = mundo(a), nome = (t) => t.acoes[saida]?.usuario ?? t.acoes[saida]; await observador(m);
    m.entrar(b);   // outra aba gravou, e o evento ainda não chegou: a guarda exibe A
    const antiga = await abrir(m, qual); assert.equal(nome(antiga), a.user.usuario, `${qual}: transição`);
    antiga.desmontar(); m.storage(null);
    assert.equal(nome(await abrir(m, qual)), b.user.usuario, `${qual}: nova sessão`);
  }
  const diretos = readdirSync(SRC, { recursive: true }).filter((p) => /\.jsx?$/.test(p) && !p.endsWith("authStorage.js") && /^(?!\s*\/\/).*getItem\(["'](token|user|role)["']/m.test(readFileSync(join(SRC, p), "utf8")));
  assert.deepEqual(diretos, [], "leitura direta fora de authStorage");
});

test("RS-07 operacoes obsoletas terminam e liberam so os proprios recursos", async () => {
  for (const [qual, p, trava] of [["relatorio", ADMIN, "loading"], ["barbeiro", BARB_A, "carregando"], ["historico", CLI_A, "loading"]]) {
    const m = mundo(p), t = await abrir(m, qual); assert.equal(t.estado(trava), true);
    m.entrar(pessoa("outro", p.role)); m.pedidos.forEach((x) => x.responder(...tudoOk(x))); await t.assentar();
    assert.equal(t.estado(trava), false, qual);
  }
  {
    const m = mundo(CLI_A); m.auto = (p) => (p.metodo === "POST" ? null : tudoOk(p)); const t = await prontaParaAgendar(m);
    t.acoes.handleAgendar({ preventDefault() {} }); await t.assentar(); assert.equal(t.estado("enviando"), true);
    m.entrar(CLI_B); m.pedidos.at(-1).responder(500, { detail: "x" }); await t.assentar();
    assert.deepEqual([t.estado("enviando"), t.estado("msgErro"), m.rotas], [false, "", []], "agendamento");
  }
  {
    const m = mundo(BARB_A); m.auto = (p) => (p.metodo === "POST" ? null : tudoOk(p)); const t = await abrir(m, "barbeiro");
    t.acoes.handleConfirmarPresenca({ _id: "1" }); await t.assentar(); assert.equal(t.estado("confirmandoPresenca"), true);
    m.entrar(BARB_B); m.pedidos.at(-1).falhar(new TypeError("rede")); await t.assentar();
    assert.deepEqual([t.estado("confirmandoPresenca"), t.estado("erroPresenca")], [false, null], "presença");
  }
  const { capturarSessao } = await sessaoLib(), fim = (p) => comPrazo(p.then(() => "concluída", (e) => e.name));
  for (const parte of ["json", "text"]) {
    const m = mundo(CLI_A), s = capturarSessao(), r = s.fetch(`${API}/x`); await folga(); m.pedidos[0].responder(200); const resposta = await r;
    m.entrar(CLI_B); assert.equal(await fim(resposta[parte]()), "SessaoObsoletaError", parte);
    assert.equal(await fim(s.fetch(`${API}/y`)), "SessaoObsoletaError"); assert.equal(m.pedidos.length, 1, "não enviado");
  }
  const m = mundo(CLI_A), r = fim(capturarSessao().fetch(`${API}/x`)); await folga(); m.pedidos[0].falhar(new TypeError("rede"));
  assert.equal(await r, "TypeError", "erro real da sessão atual preservado");
});

test("RS-08 sessoes antigas nao sao convertidas: precedencia, falhas e concorrencia", async () => {
  const { salvarSessao } = await auth(), antiga = (p, muda = () => {}) => { const m = mundo(); m.entrarAntigo(p); muda(m.loja.dados); return m; };
  const semEscrita = async (m, nome) => { let escritas = 0; m.loja.aoOperar = (op) => { if (op !== "ler") escritas += 1; }; const o = await observador(m); await m.avancar(1000); m.loja.aoOperar = () => {};
    assert.deepEqual([o.atual.estado, escritas, m.sessao()], ["ausente", 0, null], nome); };
  for (const [nome, p, muda] of ANTIGAS) await semEscrita(antiga(p, muda), nome);
  { // sessão nova com chaves antigas; ponteiro sem registro
    const m = antiga(CLI_A); m.entrarNovo(CLI_B); assert.equal((await observador(m)).atual.usuario.id, "cliB");
    m.sairOutraAba(); m.entrarAntigo(CLI_A); assert.equal((await observador(m)).atual.estado, "ausente", "ponteiro sem registro");
  }
  for (const parada of [1, 2]) { // login novo que falha ao gravar não recorre à sessão antiga
    const m = antiga(CLI_A); let n = 0; m.loja.aoOperar = (op) => { if (op === "gravar" && ++n === parada) throw new Error("cota"); };
    assert.throws(() => salvarSessao(CLI_B.token, CLI_B.user)); m.loja.aoOperar = () => {}; await semEscrita(m, `falha na escrita ${parada}`);
  }
  { // falha ao remover as chaves antigas: o login novo vale
    const m = antiga(CLI_A); m.loja.aoOperar = (op) => { if (op === "remover") throw new Error("bloqueado"); };
    salvarSessao(CLI_B.token, CLI_B.user); m.loja.aoOperar = () => {}; assert.ok(m.inteira(CLI_B)); assert.equal((await observador(m)).atual.usuario.id, "cliB");
  }
  await intercalar(() => antiga(CLI_A), observador, () => salvarSessao(CLI_B.token, CLI_B.user), async (m, k) => {
    assert.ok(m.inteira(CLI_B), `login novo, ${k}`); assert.equal((await observador(m)).atual.usuario.id, "cliB", k);
    assert.equal([...m.loja.dados.values()].some((v) => v.includes(CLI_A.token)), false, `credencial antiga restante, ${k}`);
  });
  { // aba na versão publicada: clear() e login antigo encerram a sessão nova, sem mistura
    const m = mundo(CLI_A), o = await observador(m); m.loja.dados.clear(); m.storage(null); assert.equal(o.atual.estado, "ausente");
    m.entrarAntigo(CLI_B); m.storage("token"); assert.equal(o.atual.estado, "ausente"); salvarSessao(CLI_B.token, CLI_B.user); assert.equal(o.atual.usuario.id, "cliB");
  }
});

test("RS-09 falhas de leitura, escrita, remocao e limpeza; sem acumulo", async () => {
  const { salvarSessao } = await auth(), { lerSessao, capturarSessao } = await sessaoLib(), falhar = (m, tipo) => { m.loja.aoOperar = (op) => { if (op === tipo) throw new Error("falha"); }; };
  for (const parada of [1, 2]) {
    const m = mundo(CLI_A); let n = 0; m.loja.aoOperar = (op) => { if (op === "gravar" && ++n === parada) throw new Error("cota"); };
    assert.throws(() => salvarSessao(CLI_B.token, CLI_B.user)); m.loja.aoOperar = () => {};
    assert.deepEqual([m.inteira(CLI_A), m.registros().length], [true, 1], `escrita ${parada}`);
  }
  {
    const m = mundo(CLI_A); falhar(m, "ler"); assert.equal(lerSessao().estado, "ausente");
    const o = await observador(m); assert.notEqual(o.atual.estado, "ativa"); await abrir(m, "fila"); assert.deepEqual([m.pedidos, m.sockets], [[], []]);
    m.loja.aoOperar = () => {}; m.storage(null); assert.equal(o.atual.estado, "ativa", "falha de leitura não destrói a sessão");
  }
  {
    const m = mundo(CLI_A); falhar(m, "remover"); salvarSessao(CLI_B.token, CLI_B.user); assert.ok(m.inteira(CLI_B), "limpeza falhou, login vale");
    assert.equal(capturarSessao().encerrar(), "falha", "não finge encerramento"); m.loja.aoOperar = () => {}; assert.ok(m.inteira(CLI_B));
    const t = mundo(CLI_A), tela = await abrir(t, "layoutAgenda"); falhar(t, "remover"); tela.acoes.sair(); assert.deepEqual(t.rotas, []);
  }
  const m = mundo(); const o = await observador(m);
  for (let i = 0; i < 5; i++) { salvarSessao(CLI_A.token, CLI_A.user); salvarSessao(CLI_B.token, CLI_B.user); assert.equal(m.registros().length, 1); capturarSessao().encerrar(); assert.equal(m.registros().length, 0); m.entrar(CLI_A); m.storage(null); assert.equal(o.atual.estado, "ativa"); }
});

test("RS-10 retomada: callback antes de qualquer evento nao tem efeito e avisa a guarda", async () => {
  for (const [qual, a, b, tipo] of COM_WS) for (const retomada of ["mensagem", "queda", "reconexao", "abertura"]) {
    const m = mundo(a); m.auto = tudoOk; const t = await abrir(m, qual), s = m.sockets[0];
    if (retomada !== "abertura") s.abrir(); if (retomada === "reconexao") s.cair(); await t.assentar();
    const n = m.pedidos.length, k = t.mudancas.length; m.entrar(b); m.avisosAuth = 0;
    if (retomada === "mensagem") s.mensagem({ tipo }); if (retomada === "queda") s.cair(); if (retomada === "abertura") s.abrir();
    await m.avancar(60000); await t.assentar();
    assert.deepEqual([m.pedidos.length - n, t.mudancas.length - k, m.sockets.length, m.timers()], [0, 0, 1, []], `${qual}, ${retomada}`);
    assert.ok(m.avisosAuth > 0, `${qual}, ${retomada}: guarda avisada`);
  }
  const m = mundo(CLI_A); m.auto = tudoOk; const t = await prontaParaAgendar(m); t.acoes.handleAgendar({ preventDefault() {} }); await t.assentar();
  m.entrar(CLI_B); m.avisosAuth = 0; await m.avancar(5000); assert.deepEqual([m.rotas, m.avisosAuth > 0], [[], true], "timer da agenda");
});

test("RS-11 mesma sessao em duas abas: operacao, reconexao e Sair legitimos", async () => {
  const { capturarSessao } = await sessaoLib();
  const m = mundo(BARB_A), o = await observador(m); m.auto = tudoOk;
  const t1 = await abrir(m, "barbeiro"), t2 = await abrir(m, "barbeiro"), n = m.pedidos.length;
  t1.acoes.handleChamar(); t2.acoes.handleChamar(); await t1.assentar(); await t2.assentar();
  assert.equal(m.pedidos.slice(n).filter((p) => p.metodo === "POST" && p.token === BARB_A.token).length, 2);
  m.sockets[0].abrir(); m.sockets[0].cair(); await m.avancar(1200); assert.equal(m.sockets.length, 3, "reconexão");
  const s1 = capturarSessao(), s2 = capturarSessao(); await encerrar(s2); assert.deepEqual([m.sessao(), s1.atual(), o.atual.estado], [null, false, "ausente"]);
  await encerrar(s1); assert.equal(m.sessao(), null, "repetir não tem efeito");
});

test("RS-12 limpeza concorrente nao toca em registro ainda nao publicado", async () => {
  const { salvarSessao } = await auth(), entrar = (p) => salvarSessao(p.token, p.user);
  { // A grava, suspende antes do ponteiro; B entra e limpa; A retoma
    const m = mundo(CLI_A), o = await observador(m); let conferido = false;
    m.loja.aoOperar = (op, c) => { if (op !== "gravar" || c !== PONTEIRO) return; m.loja.aoOperar = () => {};
      const deA = m.registros().filter((x) => m.loja.dados.get(x).includes(BARB_A.token)); assert.equal(deA.length, 1);
      entrar(CLI_B); m.storage(null); assert.ok(m.inteira(CLI_B)); assert.ok(m.loja.dados.has(deA[0]), "registro em publicação preservado"); conferido = true; };
    entrar(BARB_A); assert.ok(conferido); assert.ok(m.inteira(BARB_A), "publicação válida");
    assert.equal(o.atual.usuario.id, "barA"); assert.equal(m.registros().length, 1, "o substituído é removido por quem o exibia");
  }
  await intercalar(async () => { const m = mundo(CLI_A); await observador(m); return m; }, () => { entrar(BARB_A); }, (m) => { entrar(CLI_B); m.storage(null); }, (m, k) => assert.ok(m.inteira(BARB_A) || m.inteira(CLI_B), k));
  { // interrupção definitiva entre registro e ponteiro: órfão retido, nunca ativado
    const m = mundo(CLI_A); let parou = false; m.loja.aoOperar = (op, c) => { if (parou || (op === "gravar" && c === PONTEIRO)) { parou = true; throw new Error("encerrado"); } };
    try { entrar(BARB_A); } catch { /* navegador encerrado */ } m.loja.aoOperar = () => {};
    assert.ok(m.inteira(CLI_A)); entrar(CLI_B); assert.ok(m.inteira(CLI_B)); assert.equal(m.registros().length, 2, "retido: poderia estar em publicação");
  }
});

test("RS-13 credenciais antigas residuais nao restauram nem substituem sessao", async () => {
  const { capturarSessao } = await sessaoLib(), { salvarSessao } = await auth(), estado = async (m) => { const o = await observador(m); m.storage(null); await m.avancar(1000); return o.atual.estado; };
  { const m = mundo(CLI_B); m.entrarAntigo(CLI_A); assert.equal(await estado(m), "ativa"); assert.ok(m.inteira(CLI_B), "nova prevalece");
    await encerrar(capturarSessao()); m.entrarAntigo(CLI_A); assert.equal(await estado(m), "ausente", "depois do logout"); }
  { const m = mundo(); m.entrarAntigo(CLI_A); assert.equal(await estado(m), "ausente", "isolada"); await encerrar(capturarSessao()); m.entrarAntigo(CLI_A); assert.equal(await estado(m), "ausente", "isolada, depois de um Sair"); }
  { const m = mundo(); m.entrarAntigo(CLI_A); await observador(m); salvarSessao(CLI_B.token, CLI_B.user); m.entrarAntigo(CLI_A); assert.equal(await estado(m), "ativa"); assert.ok(m.inteira(CLI_B)); await encerrar(capturarSessao()); assert.equal(await estado(m), "ausente", "residual e substituída"); }
  // Escritor antigo atrasado em qualquer ponto do Sair: nada volta e nenhum registro é escrito.
  await intercalar(async () => { const m = mundo(CLI_B); m.s = capturarSessao(); m.ponteiro = m.loja.dados.get(PONTEIRO); return m; }, (m) => encerrar(m.s), (m) => { m.entrarAntigo(CLI_A); m.storage(null); }, async (m, k) => {
    assert.equal(await estado(m), "ausente", k); assert.deepEqual([m.registros(), m.loja.dados.get(PONTEIRO), m.sessao()], [[], m.ponteiro, null], k); });
});

test("RS-14 avisos isolados por geracao", async () => {
  const { salvarSessao, encerrarSessaoRecusada, obterAvisoSessao } = await auth();
  const recusarB = () => { const r = salvarSessao(CLI_B.token, CLI_B.user); encerrarSessaoRecusada(NOVO ? r.geracao : CLI_B.token, "invalida"); };
  for (const entrada of ["nova", "com residuo antigo"]) {
    const m = await comPedidoPendente(entrada)(); recusarB(); assert.equal(obterAvisoSessao(), AVISO); await recusar401(m); assert.equal(obterAvisoSessao(), AVISO, "A depois do aviso de B");
    const antes = await comPedidoPendente(entrada)(); salvarSessao(CLI_B.token, CLI_B.user); await recusar401(antes); assert.equal(obterAvisoSessao(), "", "A não avisa na sessão B");
    await intercalar(comPedidoPendente(entrada), recusar401, () => salvarSessao(CLI_B.token, CLI_B.user), (x, k) => assert.deepEqual([obterAvisoSessao(), x.inteira(CLI_B)], ["", true], k));
    await intercalar(comPedidoPendente(entrada), recusar401, recusarB, (x, k) => assert.deepEqual([obterAvisoSessao(), x.sessao()], [AVISO, null], k));
  }
  const { capturarSessao } = await sessaoLib(); const m = mundo(CLI_A); await encerrar(capturarSessao()); assert.equal(obterAvisoSessao(), "", "logout voluntário");
  assert.equal([...m.loja.dados.values()].some((v) => v.includes(CLI_A.token)), false);
});

test("RS-15 finally de tentativa anterior nao solta a trava da atual", async () => {
  const m = mundo(), logins = () => m.pedidos.filter((p) => p.url === "/auth/login"); const t = await abrir(m, "login");
  t.acoes.entrar(); await t.assentar(); logins()[0].responder(200, { access_token: CLI_A.token, user: CLI_A.user }); await t.assentar();
  const consulta = m.pedidos.at(-1); assert.equal(consulta.url, "/agendamentos/meu-agendamento");
  m.entrar(CLI_B); t.acoes.entrar(); await t.assentar(); assert.equal(logins().length, 1, "trava mantida enquanto a primeira não termina");
  consulta.responder(200, { agendamento: null }); await t.assentar(); assert.deepEqual([t.estado("entrando"), m.rotas, m.alertas], [false, [], []], "primeira concluída sem efeitos");
  t.acoes.entrar(); await t.assentar(); assert.equal(logins().length, 2); await folga();
  assert.equal(t.estado("entrando"), true, "segunda em andamento"); t.acoes.entrar(); await t.assentar(); assert.equal(logins().length, 2, "trava da segunda intacta");
  logins()[1].responder(400, { detail: "Email ou senha inválidos" }); await t.assentar(); assert.deepEqual([t.estado("entrando"), t.estado("msgErro")], [false, "Email ou senha inválidos"]);
  assert.ok(m.inteira(CLI_B), "sessão da outra aba preservada");
});

// ================================================================ RS: isolamento da sessão (R2)
const bloquear = (m, ...tipos) => { m.loja.aoOperar = (op) => { if (tipos.includes(op)) throw new Error("armazenamento"); }; };
const liberar = (m) => { m.loja.aoOperar = () => {}; };

test("RS-16 credenciais antigas nao abrem areas protegidas; novo login funciona", async () => {
  const convertida = ["convertida em desenvolvimento", null, (d) => d.set(CONVERTIDA, JSON.stringify({ geracao: "c1", token: CLI_A.token, usuario: CLI_A.user }))];
  for (const [nome, p, muda = () => {}] of [...ANTIGAS, convertida]) {
    const m = mundo(); if (p) m.entrarAntigo(p); muda(m.loja.dados);
    for (const area of ["admin", "barbeiro", "agenda", "fila"]) { const g = await montarGuarda(m, area); await m.avancar(1000); await g.atualizar(); assert.deepEqual([g.acoes.mostrar, g.acoes.destino], [false, "/login"], `${nome}, ${area}`); }
    m.auto = (x) => (x.url === "/auth/login" ? [200, { access_token: CLI_A.token, user: CLI_A.user }] : tudoOk(x));
    const t = await abrir(m, "login"); await t.acoes.entrar(); assert.ok(m.inteira(CLI_A), `${nome}: login novo`);
    assert.equal((await montarGuarda(m, "agenda")).acoes.mostrar, true, nome);
    assert.deepEqual(["token", "user", "role", CONVERTIDA].filter((c) => m.loja.dados.has(c)), [], `${nome}: resíduos removidos após o login`);
  }
});

test("RS-17 residuos e gravacoes antigas atrasadas nao substituem nem restauram sessao nova", async () => {
  const { salvarSessao } = await auth(), { capturarSessao } = await sessaoLib();
  const gravacoes = { completa: (m) => m.entrarAntigo(CLI_A), "só token": (m) => m.loja.dados.set("token", CLI_A.token), "sem token": (m) => { m.loja.dados.set("user", JSON.stringify(CLI_A.user)); m.loja.dados.set("role", "cliente"); } };
  for (const [nome, gravar] of Object.entries(gravacoes)) {
    const atrasado = (m) => { gravar(m); m.storage("token"); };
    await intercalar(async () => { const m = mundo(); await provedor(m); return m; }, () => { salvarSessao(CLI_B.token, CLI_B.user); }, atrasado, async (m, k) => {
      atrasado(m); const g = await montarGuarda(m, "agenda"); assert.ok(m.inteira(CLI_B), `${nome}, ${k}`); assert.equal(g.acoes.mostrar, true, k);
      assert.equal((await abrir(m, "layoutAgenda", g)).acoes.nomeUser, CLI_B.user.usuario, k);
      await encerrar(capturarSessao()); atrasado(m); await g.atualizar(); assert.deepEqual([g.acoes.mostrar, m.sessao()], [false, null], `${nome}, ${k}: não restaura`);
    });
  }
});

test("RS-18 arvore antiga continua na propria geracao ate ser trocada", async () => {
  for (const [qual, saida, a, b] of [["layoutAgenda", "nomeUser", CLI_A, CLI_B], ["agenda", "nomeUser", CLI_A, CLI_B], ["historico", "nomeUsuario", CLI_A, CLI_B], ["layoutFila", "nomeUser", CLI_A, CLI_B], ["fila", "nomeUser", CLI_A, CLI_B], ["topoAdmin", "usuario", ADMIN, ADMIN_2]]) {
    const m = mundo(a), g = await montarGuarda(m, AREA[qual]), nome = (t) => t.acoes[saida]?.usuario ?? t.acoes[saida]; m.auto = tudoOk;
    m.entrar(b); m.storage(null);   // B gravada e evento entregue; o React ainda não trocou a árvore
    assert.equal(nome(await abrir(m, qual, g)), a.user.usuario, `${qual}: árvore de A`);
    assert.deepEqual(m.pedidos, [], `${qual}: árvore de A não envia pedidos`);
    await g.atualizar(); const nova = await abrir(m, qual, g); assert.equal(nome(nova), b.user.usuario, `${qual}: árvore de B`);
    assert.ok(m.pedidos.every((p) => p.token === b.token), qual);
  }
  // O painel do barbeiro não exibe nome: a árvore é reconhecida pelos pedidos.
  const m = mundo(BARB_A), g = await montarGuarda(m, "barbeiro"); m.auto = tudoOk; m.entrar(BARB_B); m.storage(null);
  await abrir(m, "barbeiro", g); assert.deepEqual([m.pedidos, m.sockets], [[], []]);
  await g.atualizar(); await abrir(m, "barbeiro", g); assert.ok(m.pedidos.length > 0 && m.pedidos.every((p) => p.token === BARB_B.token));
  // Estrutural: nenhuma identidade global e nenhuma captura do armazenamento nas telas.
  for (const p of ["lib/sessao.js", "utils/authStorage.js"]) assert.equal(/^(export )?(let|var) /m.test(ler(p)), false, `${p}: variável global mutável`);
  const capturam = readdirSync(SRC, { recursive: true }).filter((p) => /\.jsx$/.test(p) && ler(p).includes("capturarSessao"));
  assert.deepEqual(capturam, []);
  const fonte = /export (function useSessao\(\) \{[\s\S]*?\n\})/.exec(ler(GUARDA))[1];
  assert.throws(() => new Function("useContext", "SessaoContext", `return ${fonte}`)(() => null)(), "fora da guarda não há sessão alternativa");
});

test("RS-19 montar e desmontar guardas nao muda a sessao de outra arvore", async () => {
  const m = mundo(CLI_A), g = await montarGuarda(m, "agenda"), nome = async () => (await abrir(m, "layoutAgenda", g)).acoes.nomeUser;
  m.entrar(CLI_B);   // evento ainda não entregue
  const outra = await montarGuarda(m, "fila"); outra.desmontar(); assert.equal(await nome(), CLI_A.user.usuario, "outra guarda");
  const paralelo = await executar(m, [PROVEDOR, "\n  return (", [valorDoContexto(PROVEDOR)]]); assert.equal(paralelo.acoes.valor.sessao.usuario.id, "cliB");
  assert.equal(await nome(), CLI_A.user.usuario, "outro provedor montado"); paralelo.desmontar(); assert.equal(await nome(), CLI_A.user.usuario, "outro provedor desmontado");
  m.storage(null); await g.atualizar(); assert.equal(await nome(), CLI_B.user.usuario, "a primeira árvore segue acompanhando");
});

test("RS-20 login de B durante o Sair de A: nada de B e tocado e o encaminhamento de A nao prevalece", async () => {
  for (const [qual, a, b] of BOTOES_SAIR) {
    const area = AREA[qual];
    await intercalar(async () => { const m = mundo(a); m.g = await montarGuarda(m, area); m.t = await abrir(m, qual, m.g); return m; }, (m) => { m.t.acoes.sair(); }, (m) => { m.entrar(b); m.storage(null); }, async (m, k) => {
      assert.ok(m.inteira(b), `${qual}, ${k}`); await m.g.atualizar(); assert.deepEqual([m.efeitos, m.rotas, m.g.acoes.mostrar], [[], [], true], `${qual}, ${k}`);
    });
    { // B publicada, mas a guarda ainda renderiza o fim de A
      const m = mundo(a), g = await montarGuarda(m, area); m.sairOutraAba(); m.storage(null); m.entrar(b); await g.atualizar(); assert.deepEqual(m.rotas, [], `${qual}: sem /login com B válida`);
      m.storage(null); await g.atualizar(); assert.deepEqual([g.acoes.mostrar, m.rotas], [true, []], qual);
    }
    { // encaminhamento para /login já iniciado quando B entra
      const m = mundo(a), g = await montarGuarda(m, area); m.sairOutraAba(); m.storage(null); await g.atualizar(); assert.deepEqual(m.rotas, ["/login"]);
      m.entrar(b); m.storage(null); await g.atualizar(); assert.deepEqual([g.acoes.mostrar, m.rotas], [true, ["/login", `/${area}`]], `${qual}: a última navegação é a de B`);
    }
  }
});

test("RS-21 falha ao sair: aviso na propria tela, sem saida aparente", async () => {
  for (const [qual, a, b] of BOTOES_SAIR) {
    for (const tipo of ["ler", "remover"]) {
      const m = mundo(a), g = await montarGuarda(m, AREA[qual]), t = await abrir(m, qual, g);
      bloquear(m, tipo); t.acoes.sair(); await t.assentar(); m.storage(null); await g.atualizar();
      assert.deepEqual([t.estado("falhaAoSair"), m.rotas, g.acoes.mostrar], [true, [], true], `${qual}, ${tipo}`);
      liberar(m); assert.ok(m.inteira(a), "registro mantido"); t.acoes.sair(); await t.assentar(); await g.atualizar();
      assert.deepEqual([t.estado("falhaAoSair"), m.sessao(), m.rotas], [false, null, ["/login"]], `${qual}, ${tipo}: nova tentativa`);
    }
    const m = mundo(a), t = await abrir(m, qual); m.entrar(b); bloquear(m, "remover"); t.acoes.sair(); await t.assentar(); liberar(m);
    assert.deepEqual([t.estado("falhaAoSair"), m.inteira(b), m.rotas], [false, true, []], `${qual}: obsoleta não é falha`);
  }
  const { capturarSessao } = await sessaoLib(); const m = mundo(CLI_A), s = capturarSessao(); assert.equal(s.encerrar(), "encerrada"); assert.equal(s.encerrar(), "obsoleta"); assert.ok(m);
  assert.ok(ler("components/AuthContext/ErroAoSair.jsx").includes("Não foi possível encerrar sua sessão. Tente novamente."));
});

test("RS-22 401 sem conseguir remover: geracao bloqueada nesta aba, sem ciclo de pedidos", async () => {
  const { salvarSessao, obterAvisoSessao } = await auth(), { capturarSessao } = await sessaoLib();
  for (const [qual, a, b, tipo] of COM_WS) for (const nova of [a, b]) for (const etapa of ["mensagem", "queda", "reconexao"]) {
    const m = mundo(a); m.auto = tudoOk; const g = await montarGuarda(m, AREA[qual]), t = await abrir(m, qual, g), s = m.sockets[0]; s.abrir(); await t.assentar();
    if (etapa === "reconexao") s.cair();
    m.auto = () => [401, {}]; bloquear(m, "remover"); await capturarSessao().fetch(`${API}/x`).catch(() => {});
    const n = m.pedidos.length; if (etapa === "mensagem") for (let i = 0; i < 3; i++) s.mensagem({ tipo }); if (etapa === "queda") s.cair(); await m.avancar(60000); await t.assentar();
    assert.deepEqual([m.pedidos.length - n, m.sockets.length, m.timers()], [0, 1, []], `${qual}, ${etapa}`);
    await g.atualizar(); assert.deepEqual([g.acoes.mostrar, m.rotas], [false, ["/login"]], `${qual}: interface protegida retirada`); assert.equal(obterAvisoSessao(), AVISO);
    // Nova autenticação, inclusive com JWT idêntico e com a remoção ainda bloqueada
    salvarSessao(nova.token, nova.user); m.auto = tudoOk; assert.equal(obterAvisoSessao(), ""); const u = await abrir(m, qual); await u.assentar();
    assert.ok(m.pedidos.length > n && m.sockets.length === 2, `${qual}: nova sessão opera`); assert.ok(m.inteira(nova)); liberar(m);
  }
  for (const falha of ["remover", "gravar"]) { const m = mundo(CLI_A), s = capturarSessao(); m.auto = () => [401, {}]; bloquear(m, falha); for (let i = 0; i < 5; i++) await s.fetch(`${API}/x`).catch(() => {}); assert.equal(m.pedidos.length, 1, `pedidos seguidos, falha ao ${falha}`); }
  { // leitura indisponível na chegada do 401; volta depois
    const m = mundo(CLI_A), s = capturarSessao(), r = s.fetch(`${API}/x`).catch((e) => e.name); await folga(); bloquear(m, "ler", "remover"); m.pedidos[0].responder(401); assert.equal(await comPrazo(r), "SessaoObsoletaError");
    liberar(m); await s.fetch(`${API}/y`).catch(() => {}); assert.equal(m.pedidos.length, 1, "continua bloqueada");
  }
  { // timer da agenda
    const m = mundo(CLI_A); m.auto = tudoOk; const t = await prontaParaAgendar(m); t.acoes.handleAgendar({ preventDefault() {} }); await t.assentar();
    m.auto = () => [401, {}]; bloquear(m, "remover"); await capturarSessao().fetch(`${API}/x`).catch(() => {}); await m.avancar(5000); assert.deepEqual(m.rotas, []);
  }
});

test("RS-23 controle: Sair legitimo e encaminhamento pela guarda", async () => {
  for (const [qual, a, b] of BOTOES_SAIR) {
    const m = mundo(a), g = await montarGuarda(m, AREA[qual]), t = await abrir(m, qual, g); assert.equal(g.acoes.mostrar, true);
    t.acoes.sair(); assert.equal(m.sessao(), null, qual); await g.atualizar(); assert.deepEqual([g.acoes.mostrar, m.rotas.at(-1)], [false, "/login"], qual);
    m.entrar(b); m.storage(null); const h = await montarGuarda(m, AREA[qual]); (await abrir(m, qual, h)).acoes.sair(); assert.equal(m.sessao(), null, `${qual}: sessão seguinte`);
  }
  for (const [area, p, destino] of [["admin", CLI_A, "/agenda"], ["fila", BARB_A, "/barbeiro"], ["agenda", ADMIN, "/admin"]]) { const m = mundo(p), g = await montarGuarda(m, area); assert.deepEqual([g.acoes.mostrar, m.rotas], [false, [destino]], area); assert.ok(m.inteira(p)); }
});
