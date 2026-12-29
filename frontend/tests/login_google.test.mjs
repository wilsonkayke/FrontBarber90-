// INT01.4.1-B3 (PC-05 e MO-01): retorno do Google preso à visita que o originou e nome no painel administrativo.
// Executa o corpo real das páginas com React, rede e SDK do Google simulados. Não prova o comportamento do SDK real.
// irDireto() troca a etapa sem alterarEtapa, que hoje recusa a troca com login pendente: simula um caminho futuro.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const API = "https://api.exemplo.test", PAGINA = "app/login/page.jsx", TOPO = "components/admin/Topbar.jsx";
process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID = "cliente-de-teste";
const ler = (arquivo) => readFileSync(join(SRC, arquivo), "utf8").replaceAll("\r\n", "\n");
const folga = async () => { for (let i = 0; i < 6; i++) await new Promise(setImmediate); };
const auth = () => import(pathToFileURL(join(SRC, "utils/authStorage.js")));
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString("base64url");
const conta = (id, role = "cliente", usuario = `Pessoa ${id}`) => ({ access_token: `${b64({ alg: "HS256" })}.${b64({ id, role })}.x`, user: { id, email: `${id}@example.com`, role, usuario } });
const A = conta("a"), B = conta("b");

// Um navegador: armazenamento, SDK global e rede são os mesmos para todas as montagens da página.
function navegador() {
  const dados = new Map(), pedidos = [], rotas = [], alertas = [];
  const loja = globalThis.localStorage = { getItem: (c) => dados.get(c) ?? null, setItem: (c, v) => { dados.set(c, String(v)); }, removeItem: (c) => { dados.delete(c); } };
  const sdk = { inicios: [], botoes: [], callback: null, comState: true };
  const janela = globalThis.window = Object.assign(new EventTarget(), { localStorage: loja, location: { search: "", href: "https://app.exemplo.test/login" }, history: { replaceState() {} },
    google: { accounts: { id: { initialize(o) { sdk.inicios.push(o); sdk.callback = o.callback; }, renderButton(el, o) { el.childElementCount = 1; el.opcoes = o; sdk.botoes.push(o); } } } } });
  const n = { pedidos, rotas, alertas, sdk, janela,
    sessao: () => { const g = dados.get("barberflow_sessao_atual"), t = g && dados.get(`barberflow_sessao:${g}`); return t ? JSON.parse(t) : null; },
    async outraAba(c) { (await auth()).salvarSessao(c.access_token, c.user); return n.sessao().geracao; },
    google: () => pedidos.filter((p) => p.url === "/auth/google").length,
    fetch: (url, o = {}) => new Promise((ok, falha) => pedidos.push({ url: url.replace(API, ""), corpo: o.body && JSON.parse(o.body), falhar: () => falha(new TypeError("rede")), responder: (s, c = {}) => ok(new Response(JSON.stringify(c), { status: s })) })) };
  globalThis.fetch = n.fetch; // usado por lib/sessao.js
  return n;
}

async function abrir(n) {
  const codigo = ler(PAGINA), deps = {}, vagas = [], mudancas = [];
  let i = 0, sujo = true, efeitos = [], montada = true, saida, dom = null;
  for (const [, lista, origem] of codigo.matchAll(/^import \{([^}]*)\} from "(\.[^"]*\/(?:lib|utils)\/[^"]*)";$/gm)) {
    const mod = await import(pathToFileURL(resolve(join(SRC, PAGINA), "..", `${origem}.js`)));
    for (const x of lista.split(",").map((y) => y.trim()).filter(Boolean)) deps[x] = mod[x];
  }
  const inicio = codigo.indexOf("export default function"), fim = codigo.indexOf("\n  return (\n    <>", inicio); assert.ok(fim > inicio);
  const roteador = { replace: (r) => n.rotas.push(r), push: (r) => n.rotas.push(r) };
  const amb = { ...deps, API_URL: API, window: n.janela, fetch: n.fetch, alert: (x) => n.alertas.push(x), console: { log() {}, warn() {}, error() {} }, performance: { now: () => 0 },
    document: { getElementById: (id) => dom?.[id] ?? null }, ResizeObserver: class { constructor(f) { if (dom) dom.redimensionar = f; } observe() {} disconnect() {} },
    setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {}, useRouter: () => roteador,
    useState: (ini) => { const k = i++; vagas[k] ??= { v: typeof ini === "function" ? ini() : ini }; const s = vagas[k]; return [s.v, (x) => { if (!montada) { mudancas.push(k); return; } s.v = typeof x === "function" ? x(s.v) : x; sujo = true; }]; },
    useRef: (v) => (vagas[i] ??= { current: v }, vagas[i++]), useEffect: (f, d) => { efeitos.push({ k: i++, f, d }); } };
  const componente = new Function(...Object.keys(amb), `${codigo.slice(inicio, fim).replace("export default function", "return function")}\n  return { etapa, msgErro, msgSucesso, entrando, ir: alterarEtapa, irDireto: setEtapa, entrar, setEmail, setSenha };\n}`)(...Object.values(amb));
  const novoDom = () => ({ googleContainer: { clientWidth: 380 }, googleButton: { childElementCount: 0, opcoes: null, replaceChildren() { this.childElementCount = 0; } } });
  const t = { mudancas, get p() { return saida; },
    async assentar() { for (let v = 0; v < 6; v++) { if (sujo && montada) { sujo = false; i = 0; efeitos = []; saida = componente(); dom = saida.etapa === "inicio" ? dom ?? novoDom() : null;
      const mudaram = efeitos.filter(({ k, d }) => { const a = vagas[k]; return !(a && d && a.d.length === d.length && d.every((x, j) => Object.is(x, a.d[j]))); });
      for (const { k } of mudaram) vagas[k]?.limpar?.(); for (const { k, f, d } of mudaram) vagas[k] = { d: d ?? [], f, limpar: f() }; } await folga(); } return t; },
    async ir(e) { saida.ir(e); return t.assentar(); }, async irDireto(e) { saida.irDireto(e); return t.assentar(); },
    async strictMode() { const ef = vagas.filter((v) => v?.f); for (const v of ef) v.limpar?.(); for (const v of ef) v.limpar = v.f(); return t.assentar(); },
    async redimensionar(l) { dom.googleContainer.clientWidth = l; dom.redimensionar(); return t.assentar(); },
    // Janela do Google aberta agora pelo botão visível. Ao concluir, o SDK chama o callback registrado por último.
    clicar() { const { state, click_listener } = dom.googleButton.opcoes; click_listener?.(); return async (credential = `cred-${Math.random()}`, callback = n.sdk.callback) => { callback({ credential, ...(n.sdk.comState && state !== undefined ? { state } : {}) }); return t.assentar(); }; },
    async responder(...r) { n.pedidos.at(-1).responder(...r); return t.assentar(); },
    desmontar() { montada = false; dom = null; for (const v of vagas) v?.limpar?.(); } };
  return t.assentar();
}
function coletor() { const falhas = []; return { falhas, caso: async (nome, f) => { try { await f(); } catch (e) { falhas.push(`${nome}: ${e.message.split("\n")[0]}`); } } }; }
const mensagens = (t) => [t.p.msgErro, t.p.msgSucesso, t.p.entrando];
const LIMPO = ["", "", false];

test("LG-06 retorno ou resposta do Google fora de validade nao tem efeito", async () => {
  const { falhas, caso } = coletor();
  await caso("retorno após desmontar", async () => { const n = navegador(), t = await abrir(n), concluir = t.clicar(); t.desmontar(); await concluir(); assert.deepEqual([n.google(), n.sessao(), t.mudancas.length], [0, null, 0], "sem efeito"); });
  for (const etapa of ["login", "cadastro", "recuperar"]) await caso(`retorno em ${etapa}`, async () => { const n = navegador(), t = await abrir(n), concluir = t.clicar(); await t.ir(etapa); await concluir(); assert.deepEqual([n.google(), t.p.etapa, ...mensagens(t)], [0, etapa, ...LIMPO], "sem efeito"); });
  await caso("retorno de visita anterior", async () => {
    const n = navegador(), t = await abrir(n), antiga = t.clicar(); await t.ir("login"); await t.ir("inicio"); const atual = t.clicar();
    await antiga("velha"); assert.equal(n.google(), 0, "visita anterior recusada"); await atual("nova"); assert.deepEqual([n.google(), n.pedidos[0].corpo], [1, { token: "nova" }], "visita atual aceita");
  });
  await caso("janela aberta pela página anterior", async () => { const n = navegador(), velha = await abrir(n), concluir = velha.clicar(); velha.desmontar(); const t = await abrir(n); await concluir(); assert.deepEqual([n.google(), ...mensagens(t)], [0, ...LIMPO], "recusado na página nova"); await t.clicar()(); assert.equal(n.google(), 1); });
  for (const [nome, r] of Object.entries({ 200: [200, A], 401: [401, { detail: "x" }], 503: [503, { detail: "x" }], rede: null })) {
    const entregar = async (n, t) => { if (r) n.pedidos[0].responder(...r); else n.pedidos[0].falhar(); await t.assentar(); };
    await caso(`resposta ${nome} após desmontar`, async () => { const n = navegador(), t = await abrir(n); await t.clicar()(); t.desmontar(); await entregar(n, t); assert.deepEqual([n.sessao(), n.rotas, t.mudancas.length, n.pedidos.length], [null, [], 0, 1], "sem sessão nem navegação"); });
    await caso(`resposta ${nome} em outra etapa`, async () => {
      const n = navegador(), t = await abrir(n); await t.clicar()(); await t.irDireto("login"); await entregar(n, t); assert.deepEqual([n.sessao(), n.rotas, ...mensagens(t)], [null, [], ...LIMPO], "sem efeito");
      t.p.entrar(); await t.assentar(); assert.equal(n.pedidos.at(-1).url, "/auth/login", "recurso liberado");
    });
    await caso(`resposta ${nome} da página anterior`, async () => {
      const n = navegador(), velha = await abrir(n); await velha.clicar()(); velha.desmontar(); const t = await abrir(n); await t.clicar()(); await entregar(n, t);
      assert.deepEqual([n.sessao(), ...mensagens(t)], [null, "", "", true], "tentativa nova intacta"); n.pedidos[1].responder(200, conta("b", "admin")); await t.assentar(); assert.deepEqual([n.sessao().usuario.id, n.rotas], ["b", ["/admin"]]);
    });
  }
  for (const [nome, outra] of [["outra conta", B], ["mesmo JWT", A]]) for (const previa of [false, true]) await caso(`${nome} em outra aba${previa ? ", com sessão prévia" : ""}`, async () => {
    const n = navegador(); if (previa) await n.outraAba(conta("previa")); const t = await abrir(n); await t.clicar()(); const g = await n.outraAba(outra); await t.responder(200, A);
    assert.deepEqual([n.sessao().geracao === g, n.rotas, ...mensagens(t)], [true, [], ...LIMPO], "sessão posterior preservada"); await t.clicar()(); assert.equal(n.google(), 2, "nova tentativa livre");
  });
  for (const r of [[200, { agendamento: null }], [200, { agendamento: { status: "agendado" } }], [403], [500], [401], null]) await caso(`consulta pós-login ${r?.[0] ?? "rede"} após desmontar`, async () => {
    const n = navegador(), t = await abrir(n); await t.clicar()(); await t.responder(200, A); assert.equal(n.pedidos.length, 2); t.desmontar(); if (r) n.pedidos[1].responder(...r); else n.pedidos[1].falhar(); await t.assentar();
    assert.deepEqual([n.rotas, n.alertas, t.mudancas.length, n.sessao()?.usuario.id ?? null], [[], [], 0, r?.[0] === 401 ? null : "a"], "não navega; sessão legítima fica");
  });
  assert.deepEqual(falhas, []);
});

test("LG-07 login Google legitimo", async () => {
  const { falhas, caso } = coletor();
  for (const [role, rota] of [["admin", "/admin"], ["barbeiro", "/barbeiro"], ["cliente", "/agenda"]]) await caso(role, async () => {
    const n = navegador(), t = await abrir(n), c = conta("c", role, "João"); await t.clicar()("cred-1"); assert.deepEqual([n.pedidos[0].corpo, t.p.entrando], [{ token: "cred-1" }, true]);
    await t.responder(200, c); if (role === "cliente") await t.responder(200, { agendamento: null });
    const s = n.sessao(); assert.deepEqual([s.token, s.usuario, n.rotas, t.p.msgErro, t.p.entrando], [c.access_token, c.user, [rota], "", false]); assert.equal(globalThis.localStorage.getItem("barberflow_last_login"), "google");
  });
  await caso("sessão prévia é substituída", async () => { const n = navegador(); await n.outraAba(B); const t = await abrir(n); await t.clicar()(); await t.responder(200, conta("a", "admin")); assert.deepEqual([n.sessao().usuario.id, n.rotas], ["a", ["/admin"]]); });
  await caso("API anterior, sem o nome", async () => { const n = navegador(), t = await abrir(n), c = conta("c", "admin"); delete c.user.usuario; await t.clicar()(); await t.responder(200, c); assert.deepEqual([n.sessao().usuario, n.rotas], [c.user, ["/admin"]]); });
  await caso("retorno duplicado", async () => {
    const n = navegador(), t = await abrir(n), concluir = t.clicar(); await concluir("c1"); await concluir("c1"); await concluir("c2"); assert.equal(n.google(), 1, "durante o pedido");
    await t.responder(503, { detail: "Indisponível" }); await concluir("c1"); assert.deepEqual([n.google(), t.p.msgErro], [1, "Indisponível"], "credencial já usada"); await t.clicar()("c3"); assert.deepEqual([n.google(), t.p.msgErro], [2, ""], "nova tentativa");
  });
  await caso("sem credencial", async () => { const n = navegador(), t = await abrir(n); await t.clicar()(""); assert.deepEqual([n.google(), t.p.msgErro], [0, "Não foi possível autenticar com o Google."]); });
  await caso("volta à etapa", async () => { const n = navegador(), t = await abrir(n); await t.ir("login"); await t.ir("inicio"); await t.clicar()(); assert.equal(n.google(), 1); });
  await caso("nova montagem", async () => { const n = navegador(), v = await abrir(n); v.desmontar(); const t = await abrir(n); await t.clicar()(); assert.equal(n.google(), 1); });
  await caso("StrictMode", async () => { const n = navegador(), t = await abrir(n); await t.strictMode(); await t.clicar()(); assert.equal(n.google(), 1, "botão redesenhado"); await t.responder(200, conta("a", "admin")); assert.deepEqual(n.rotas, ["/admin"]); });
  await caso("largura muda com a janela do Google aberta", async () => { const n = navegador(), t = await abrir(n), concluir = t.clicar(); await t.redimensionar(300); assert.equal(n.sdk.botoes.at(-1).width, 300); await concluir(); assert.equal(n.google(), 1); });
  await caso("SDK sem state", async () => { const n = navegador(); n.sdk.comState = false; const t = await abrir(n); await t.clicar()(); assert.equal(n.google(), 0, "sem origem comprovada"); const u = await abrir(navegador()); assert.ok(u); });
  await caso("opções do SDK", async () => {
    const n = navegador(), t = await abrir(n); await t.ir("login"); await t.ir("inicio"); assert.equal(n.sdk.inicios.length, 1, "initialize uma vez por página"); assert.deepEqual(Object.keys(n.sdk.inicios[0]).sort(), ["callback", "client_id"]);
    for (const { state, click_listener, ...resto } of n.sdk.botoes) { void state; assert.equal(typeof click_listener, "function"); assert.deepEqual(resto, { theme: "outline", size: "large", width: 380, shape: "rectangular", text: "continue_with", logo_alignment: "center" }); }
    assert.doesNotMatch(ler(PAGINA), /auto_select|\.prompt\(|disableAutoSelect|g_state/);
  });
  assert.deepEqual(falhas, []);
});

test("MO-01 painel administrativo mostra o nome da propria sessao ou Administrador", async () => {
  const codigo = ler(TOPO), inicio = codigo.indexOf("export default function"), fim = codigo.indexOf("\n  return (", inicio), expressao = /Olá, \{(.*)\}\n/.exec(codigo)[1];
  const mostrar = (usuario, montado = true) => new Function("useRouter", "useState", "useEffect", "useSessao", `${codigo.slice(inicio, fim).replace("export default function", "return function")}\n return ${expressao};\n}`)(
    () => ({}), (v) => [v === false ? montado : v, () => {}], () => {}, () => ({ usuario, encerrar() {} }))();
  const n = navegador(); await n.outraAba(conta("z", "admin", "Outra Geração")); // sessão mais recente no armazenamento
  assert.equal(mostrar({ usuario: "Maria" }), "Maria"); assert.equal(mostrar({ usuario: "adm@example.com" }), "adm@example.com");
  for (const u of [null, undefined, {}, { usuario: null }, { usuario: "" }, { usuario: "   " }, { usuario: 7 }, { usuario: {} }]) assert.equal(mostrar(u), "Administrador", JSON.stringify(u));
  assert.equal(mostrar({ usuario: "Maria" }, false), "Administrador", "antes de montar, igual ao HTML do servidor");
  assert.doesNotMatch(codigo, /localStorage|lerSessao|capturarSessao/);
  for (const f of readdirSync(SRC, { recursive: true })) if (/\.jsx?$/.test(f)) assert.doesNotMatch(ler(f), /Felipe/, f);
});
