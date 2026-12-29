// INT01.4.1-B3-R1-B (RC-16 a RC-19 e OB-21): origem do retorno do Google e tentativas de login presas à visita e à sessão.
// Executa o corpo real das páginas com React, rede e SDK do Google simulados. Não prova o comportamento do SDK real.
// irDireto() troca a etapa sem alterarEtapa, que hoje recusa a troca com login pendente: simula um caminho futuro.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const API = "https://api.exemplo.test", PAGINA = "app/login/page.jsx";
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
  const n = { dados, pedidos, rotas, alertas, sdk, janela,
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
  const componente = new Function(...Object.keys(amb), `${codigo.slice(inicio, fim).replace("export default function", "return function")}\n  return { etapa, msgErro, msgSucesso, entrando, ultimoMetodo, ir: alterarEtapa, irDireto: setEtapa, entrar, setEmail, setSenha };\n}`)(...Object.values(amb));
  const novoDom = () => ({ googleContainer: { clientWidth: 380 }, googleButton: { childElementCount: 0, opcoes: null, replaceChildren() { this.childElementCount = 0; } } });
  const t = { mudancas, get p() { return saida; }, get botao() { return dom?.googleButton; }, refs: () => vagas.map((v) => v?.current),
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

const NAO_CONCLUIDO = "O login não foi concluído. Tente novamente.", SEM_ORIGEM = "Não foi possível autenticar com o Google.", RECUSADA = "Sua sessão não é mais válida. Entre novamente.";
const ADM = conta("a", "admin"), PREVIA = conta("previa");
const sair = async (n) => (await auth()).encerrarGeracao(n.sessao().geracao);
const recusar = async (n) => (await auth()).encerrarSessaoRecusada(n.sessao().geracao);
const responderErro = async (n, t, r) => { if (r) n.pedidos.at(-1).responder(...r); else n.pedidos.at(-1).falhar(); return t.assentar(); };
const entregar = async (n, t, state) => { n.sdk.callback({ credential: "c", ...(state === undefined ? {} : { state }) }); return t.assentar(); };
const semLeitura = () => { const ler = localStorage.getItem; localStorage.getItem = () => { throw new Error("leitura"); }; return () => { localStorage.getItem = ler; }; };

test("LG-08 origem do callback: so o state vigente e nao consumido inicia login", async () => {
  const { falhas, caso } = coletor();
  for (const state of [undefined, null, ""]) await caso(`state ${JSON.stringify(state)}`, async () => {
    const n = navegador(), t = await abrir(n); await entregar(n, t, state); assert.deepEqual([n.google(), ...mensagens(t)], [0, SEM_ORIGEM, "", false], "recusado com aviso");
    await t.clicar()(); assert.deepEqual([n.google(), t.p.msgErro], [1, ""], "tentativa voluntária"); await entregar(n, t, state); assert.deepEqual([n.google(), ...mensagens(t)], [1, "", "", true], "não interfere na pendente");
    await t.responder(200, ADM); assert.deepEqual([n.sessao().usuario.id, n.rotas], ["a", ["/admin"]]); await entregar(n, t, state); assert.equal(t.p.msgErro, "", "depois do login, silêncio");
  });
  for (const state of ["outro", "1", 7, {}]) await caso(`state desconhecido ${JSON.stringify(state)}`, async () => { const n = navegador(), t = await abrir(n); await entregar(n, t, state); assert.deepEqual([n.google(), ...mensagens(t)], [0, ...LIMPO], "silêncio"); });
  await caso("sem state com outra sessão ativa", async () => { const n = navegador(), t = await abrir(n); await n.outraAba(B); await entregar(n, t); assert.deepEqual([n.google(), ...mensagens(t)], [0, ...LIMPO]); });
  for (const etapa of ["login", "cadastro", "recuperar"]) await caso(`sem state em ${etapa}`, async () => { const n = navegador(), t = await abrir(n); await t.ir(etapa); await entregar(n, t); assert.deepEqual([n.google(), ...mensagens(t)], [0, ...LIMPO]); });
  await caso("sem state após desmontar", async () => { const n = navegador(), t = await abrir(n); t.desmontar(); await entregar(n, t); assert.deepEqual([n.google(), t.mudancas.length], [0, 0]); });
  await caso("visita anterior", async () => { const n = navegador(), t = await abrir(n), velha = t.clicar(); await t.ir("login"); await t.ir("inicio"); await velha(); assert.deepEqual([n.google(), ...mensagens(t)], [0, ...LIMPO]); await t.clicar()(); assert.equal(n.google(), 1); });
  await caso("consumido durante a tentativa", async () => { const n = navegador(), t = await abrir(n), c = t.clicar(); await c("1"); await c("2"); assert.deepEqual([n.google(), ...mensagens(t)], [1, "", "", true]); });
  await caso("sem credencial, state válido", async () => { const n = navegador(), t = await abrir(n), c = t.clicar(); await c(""); assert.deepEqual([n.google(), t.p.msgErro], [0, SEM_ORIGEM]); await c("x"); assert.equal(n.google(), 0, "state consumido"); });
  assert.deepEqual(falhas, []);
});

test("LG-09 state aleatorio de 128 bits, sem alternativa previsivel", async () => {
  const { falhas, caso } = coletor(), modulo = (c) => import(`${pathToFileURL(join(SRC, "lib/visitaGoogle.js"))}?contexto=${c}`), gerar = crypto.getRandomValues;
  const falharAleatorio = () => { crypto.getRandomValues = () => { throw new Error("indisponível"); }; return () => { crypto.getRandomValues = gerar; }; };
  await caso("formato e fonte", async () => { const pedidos = [], { novaVisita } = await modulo("x"); crypto.getRandomValues = (b) => { pedidos.push(b.length); return gerar.call(crypto, b); }; try { assert.match(novaVisita(), /^[0-9a-f]{32}$/); } finally { crypto.getRandomValues = gerar; } assert.deepEqual(pedidos, [16]); });
  await caso("contextos distintos", async () => { const a = await modulo("a"), b = await modulo("b"), v = Array.from({ length: 200 }, (_, i) => (i % 2 ? a : b).novaVisita()); assert.equal(new Set(v).size, 200, "repetição observada"); });
  await caso("página: cada visita, remontagem e tentativa", async () => {
    const n = navegador(), t = await abrir(n), vistos = [n.sdk.botoes.at(-1).state]; const anotar = () => vistos.push(n.sdk.botoes.at(-1).state);
    await t.ir("login"); await t.ir("inicio"); anotar(); await t.clicar()(); anotar(); await responderErro(n, t, null); t.desmontar(); await abrir(n); anotar();
    assert.equal(new Set(vistos).size, 4); for (const v of vistos) assert.match(v, /^[0-9a-f]{32}$/);
  });
  await caso("falha na geração", async () => {
    const voltar = falharAleatorio(); try {
      const n = navegador(), t = await abrir(n); assert.equal(n.sdk.botoes.length, 0, "sem botão"); for (const s of [undefined, null, "", "1", "null"]) await entregar(n, t, s); assert.equal(n.google(), 0);
      voltar(); await t.ir("login"); await t.ir("inicio"); await t.clicar()(); assert.equal(n.google(), 1, "recupera na próxima visita");
    } finally { voltar(); }
  });
  await caso("falha ao renovar", async () => { const n = navegador(), t = await abrir(n), c = t.clicar(), voltar = falharAleatorio(); try { await c("1"); assert.deepEqual([n.google(), t.botao.childElementCount], [1, 0], "botão gasto removido; tentativa segue"); await c("2"); assert.equal(n.google(), 1); } finally { voltar(); } });
  for (const f of ["lib/visitaGoogle.js", PAGINA]) assert.doesNotMatch(ler(f), /Math\.random/, f);
  assert.deepEqual(falhas, []);
});

test("LG-10 state de uso unico: nenhuma repeticao inicia outro pedido", async () => {
  const { falhas, caso } = coletor(), enviadas = (n) => n.pedidos.filter((p) => p.url === "/auth/google").map((p) => p.corpo.token);
  for (const [nome, r] of [["503", [503, { detail: "x" }]], ["401", [401, { detail: "x" }]], ["rede", null], ["sucesso", [200, ADM]]]) {
    await caso(`A, B, A após ${nome}`, async () => {
      const n = navegador(), t = await abrir(n), a = t.clicar(); await a("A"); await a("A"); await responderErro(n, t, r); const b = t.clicar(); await a("A"); await b("B"); await responderErro(n, t, r); await a("A"); await b("B"); await b("C");
      assert.deepEqual(enviadas(n), ["A", "B"]); await t.clicar()("D"); assert.deepEqual(enviadas(n), ["A", "B", "D"], "nova tentativa livre");
      assert.equal(t.refs().some((x) => ["A", "B", "D"].includes(x)), false, "credencial retida"); assert.equal([...n.dados.values()].some((v) => /"[ABD]"/.test(v)), false);
    });
  }
  await caso("mudança de etapa", async () => { const n = navegador(), t = await abrir(n), a = t.clicar(); await a("A"); await responderErro(n, t, null); await t.ir("login"); await t.ir("inicio"); await a("A"); await t.clicar()("B"); await responderErro(n, t, null); await a("A"); assert.deepEqual(enviadas(n), ["A", "B"]); });
  await caso("remontagem", async () => { const n = navegador(), v = await abrir(n), a = v.clicar(); await a("A"); await responderErro(n, v, null); v.desmontar(); const t = await abrir(n); await a("A"); await t.assentar(); assert.deepEqual(enviadas(n), ["A"]); await t.clicar()("B"); assert.deepEqual(enviadas(n), ["A", "B"]); });
  await caso("renovar o botão não invalida a tentativa aceita", async () => {
    const n = navegador(), t = await abrir(n), antes = t.botao.opcoes.state; await t.clicar()("A"); const durante = t.botao.opcoes.state; assert.notEqual(durante, antes); await t.redimensionar(300); assert.equal(t.botao.opcoes.state, durante, "largura não troca o state");
    await t.responder(200, ADM); assert.deepEqual([n.sessao().usuario.id, n.rotas], ["a", ["/admin"]]);
  });
  await caso("retorno do botão novo durante a tentativa", async () => { const n = navegador(), t = await abrir(n); await t.clicar()("A"); const c = t.clicar(); await c("B"); assert.deepEqual(enviadas(n), ["A"]); await responderErro(n, t, null); await c("B"); assert.deepEqual(enviadas(n), ["A"], "também gasto"); await t.clicar()("C"); assert.deepEqual(enviadas(n), ["A", "C"]); });
  await caso("duas janelas abertas", async () => { const n = navegador(), t = await abrir(n), j1 = t.clicar(), j2 = t.clicar(); await j2("2"); await responderErro(n, t, null); await j1("1"); assert.deepEqual(enviadas(n), ["2"], "vale a primeira concluída"); });
  assert.deepEqual(falhas, []);
  assert.doesNotMatch(ler(PAGINA), /ultimaCredencial/);
});

// Cenários comuns aos dois logins. "iniciar" faz uma tentativa na página aberta.
async function concorrencia(caso, etapa, iniciar) {
  const c = (nome, f) => caso(nome, async () => { const n = navegador(), t = await abrir(n); if (etapa !== "inicio") await t.ir(etapa); await f(n, t, () => iniciar(n, t)); });
  const final = (n, t) => [n.sessao()?.usuario.id ?? null, n.rotas, ...mensagens(t)];
  const NADA = [null, [], ...LIMPO], AVISO = [null, [], NAO_CONCLUIDO, "", false], ENTROU = ["a", ["/admin"], "", "Login realizado com sucesso!", false];
  const refazer = async (n, t, ini) => { await ini(); assert.deepEqual(mensagens(t), ["", "", true], "nova tentativa limpa o aviso"); await t.responder(200, ADM); assert.deepEqual(final(n, t), ENTROU, "nova tentativa conclui"); };
  await c("1 sem sessão", async (n, t, ini) => { await ini(); await t.responder(200, ADM); assert.deepEqual(final(n, t), ENTROU); });
  await c("2 anterior ativa", async (n, t, ini) => { await n.outraAba(PREVIA); await ini(); await t.responder(200, ADM); assert.deepEqual(final(n, t), ENTROU); });
  await c("3 logout da anterior", async (n, t, ini) => { await n.outraAba(PREVIA); await ini(); await sair(n); await t.responder(200, ADM); assert.deepEqual(final(n, t), AVISO); await refazer(n, t, ini); });
  await c("3b logout antes de iniciar", async (n, t, ini) => { await n.outraAba(PREVIA); await sair(n); await ini(); await t.responder(200, ADM); assert.deepEqual(final(n, t), ENTROU); });
  await c("4 anterior recusada por 401", async (n, t, ini) => { await n.outraAba(PREVIA); await ini(); await recusar(n); await t.responder(200, ADM); assert.deepEqual(final(n, t), ENTROU); });
  await c("4b recusada antes de iniciar", async (n, t, ini) => { await n.outraAba(PREVIA); await recusar(n); await ini(); await t.responder(200, ADM); assert.deepEqual(final(n, t), ENTROU); });
  await c("4c recusa vista por outra aba (só o aviso gravado)", async (n, t, ini) => { await n.outraAba(PREVIA); await ini(); const g = n.sessao().geracao; n.dados.delete(`barberflow_sessao:${g}`); n.dados.set(`barberflow_aviso_sessao:${g}`, "recusada"); await t.responder(200, ADM); assert.deepEqual(final(n, t), ENTROU); });
  for (const [nome, outra] of [["5 outra conta entra", B], ["7 mesmo JWT entra", ADM]]) for (const previa of [false, true]) await c(`${nome}${previa ? " sobre a anterior" : ""}`, async (n, t, ini) => {
    if (previa) await n.outraAba(PREVIA); await ini(); const g = await n.outraAba(outra); await t.responder(200, ADM); assert.deepEqual([n.sessao().geracao === g, n.rotas, ...mensagens(t)], [true, [], ...LIMPO]); await ini(); assert.equal(t.p.entrando, true, "trava liberada"); });
  for (const [nome, outra] of [["6 outra conta entra e sai", B], ["7b mesmo JWT entra e sai", ADM]]) await c(nome, async (n, t, ini) => { await ini(); await n.outraAba(outra); await sair(n); await t.responder(200, ADM); assert.deepEqual(final(n, t), AVISO); await refazer(n, t, ini); });
  await c("6b outra conta entra e é recusada", async (n, t, ini) => { await ini(); await n.outraAba(B); await recusar(n); await t.responder(200, ADM); assert.deepEqual(final(n, t), AVISO); });
  await c("8 leitura falha ao iniciar", async (n, t, ini) => { const voltar = semLeitura(); try { await ini(); } finally { voltar(); } assert.deepEqual([n.pedidos.length, ...mensagens(t)], [0, NAO_CONCLUIDO, "", false], "nenhum pedido"); await refazer(n, t, ini); });
  for (const previa of [false, true]) await c(`8b leitura falha ao concluir${previa ? ", com outra sessão gravada" : ""}`, async (n, t, ini) => { await ini(); if (previa) await n.outraAba(B); const voltar = semLeitura(); try { await t.responder(200, ADM); } finally { voltar(); } assert.deepEqual(final(n, t), [previa ? "b" : null, [], NAO_CONCLUIDO, "", false]); });
  await c("9 registro incoerente desde antes", async (n, t, ini) => { for (const texto of ["{", "null", JSON.stringify({ geracao: "g", token: ADM.access_token, usuario: B.user })]) { n.dados.set("barberflow_sessao_atual", "g"); n.dados.set("barberflow_sessao:g", texto); n.rotas.length = 0; await ini(); await t.responder(200, ADM); assert.deepEqual(final(n, t), ENTROU, texto); } });
  await c("9b registro estragado durante", async (n, t, ini) => { await n.outraAba(PREVIA); await ini(); n.dados.set(`barberflow_sessao:${n.sessao().geracao}`, "[]"); await t.responder(200, ADM); assert.deepEqual([n.rotas, ...mensagens(t)], [[], NAO_CONCLUIDO, "", false]); });
  await c("versão antiga limpa tudo", async (n, t, ini) => { await n.outraAba(PREVIA); await ini(); n.dados.clear(); await t.responder(200, ADM); assert.deepEqual(final(n, t), AVISO); });
  for (const [nome, r] of [["401", [401, { detail: "Falha" }]], ["503", [503, { detail: "Falha" }]], ["rede", null]]) {
    const texto = r ? "Falha" : "Erro ao conectar com o servidor.";
    await c(`erro ${nome} com outra sessão ativa`, async (n, t, ini) => { await ini(); await n.outraAba(B); await responderErro(n, t, r); assert.deepEqual(final(n, t), ["b", [], ...LIMPO]); });
    await c(`erro ${nome} da própria tentativa`, async (n, t, ini) => { await ini(); await responderErro(n, t, r); assert.deepEqual(final(n, t), [null, [], texto, "", false]); await refazer(n, t, ini); });
    await c(`erro ${nome} após desmontar`, async (n, t, ini) => { await ini(); t.desmontar(); await responderErro(n, t, r); assert.deepEqual([n.sessao(), n.rotas, t.mudancas.length], [null, [], 0]); });
  }
  await c("sucesso após desmontar", async (n, t, ini) => { await ini(); t.desmontar(); await t.responder(200, ADM); assert.deepEqual([n.sessao(), n.rotas, t.mudancas.length, n.alertas], [null, [], 0, []]); });
  for (const r of [[200, ADM], [401, { detail: "x" }], null]) for (const volta of [false, true]) await c(`resposta ${r?.[0] ?? "rede"} em ${volta ? "nova visita à mesma etapa" : "outra etapa"} (troca simulada)`, async (n, t, ini) => {
    await ini(); await t.irDireto("cadastro"); if (volta) await t.irDireto(etapa); await responderErro(n, t, r); assert.deepEqual(final(n, t), NADA); t.p.entrar(); await t.assentar(); assert.equal(n.pedidos.at(-1).url, "/auth/login", "trava liberada"); });
  for (const r of [[200, ADM], [401, { detail: "x" }], null]) await c(`resposta ${r?.[0] ?? "rede"} da página anterior`, async (n, t, ini) => {
    await ini(); t.desmontar(); const u = await abrir(n); if (etapa !== "inicio") await u.ir(etapa); await iniciar(n, u); if (r) n.pedidos[0].responder(...r); else n.pedidos[0].falhar(); await u.assentar();
    assert.deepEqual([n.sessao(), n.rotas, t.mudancas.length, ...mensagens(u)], [null, [], 0, "", "", true]); await iniciar(n, u); assert.equal(n.pedidos.length, 2, "trava da nova intacta"); await u.responder(200, ADM); assert.deepEqual(final(n, u), ENTROU); });
  // Consulta pós-login
  const consulta = (nome, f) => c(`consulta: ${nome}`, async (n, t, ini) => { await ini(); await t.responder(200, A); assert.equal(n.pedidos.at(-1).url, "/agendamentos/meu-agendamento"); await f(n, t, ini); });
  await consulta("sem agendamento", async (n, t) => { await t.responder(200, { agendamento: null }); assert.deepEqual([n.sessao().usuario.id, n.rotas, t.p.entrando], ["a", ["/agenda"], false]); });
  await consulta("com agendamento", async (n, t) => { await t.responder(200, { agendamento: { status: "chamado" } }); assert.deepEqual(n.rotas, ["/fila"]); });
  await consulta("outra sessão entra", async (n, t) => { await n.outraAba(B); await t.responder(200, { agendamento: null }); assert.deepEqual(final(n, t), ["b", [], ...LIMPO]); });
  await consulta("logout", async (n, t, ini) => { await sair(n); await t.responder(200, { agendamento: null }); assert.deepEqual(final(n, t), AVISO); await refazer(n, t, ini); });
  await consulta("401", async (n, t) => { await t.responder(401); assert.deepEqual(final(n, t), [null, [], RECUSADA, "", false]); });
  await consulta("500 avisa e mantém a sessão", async (n, t) => { await t.responder(500); assert.deepEqual([n.alertas.length, n.sessao().usuario.id, n.rotas], [1, "a", []]); });
  for (const r of [[200, { agendamento: null }], [403], [500], [401], null]) await consulta(`${r?.[0] ?? "rede"} após desmontar`, async (n, t) => { t.desmontar(); await responderErro(n, t, r); assert.deepEqual([n.rotas, n.alertas, t.mudancas.length], [[], [], 0]); });
  // Limitação aceita: sem atomicidade, uma sessão publicada entre a conferência e a gravação é substituída. O que se exige é que fique uma sessão inteira.
  await c("janela não atômica", async (n, t, ini) => { const { salvarSessao } = await auth(); await ini(); const gravar = localStorage.setItem; let uma = true; localStorage.setItem = (k, v) => { if (uma && k.startsWith("barberflow_sessao:")) { uma = false; salvarSessao(B.access_token, B.user); } gravar(k, v); }; await t.responder(200, ADM); assert.equal(uma, false); const s = n.sessao(); assert.ok([ADM, B].some((x) => x.access_token === s.token && x.user.id === s.usuario.id)); });
}

test("LG-11 login Google e mudancas de sessao em outra aba", async () => {
  const { falhas, caso } = coletor(); await concorrencia(caso, "inicio", async (n, t) => t.clicar()());
  assert.deepEqual(falhas, []);
});

test("LA-01 login por e-mail e senha: mesmas protecoes e fluxos legitimos", async () => {
  const { falhas, caso } = coletor(), entrar = async (n, t) => { t.p.entrar(); return t.assentar(); }; await concorrencia(caso, "login", entrar);
  for (const [role, rota] of [["admin", "/admin"], ["barbeiro", "/barbeiro"], ["cliente", "/agenda"]]) await caso(role, async () => {
    const n = navegador(), t = await abrir(n), c = conta("c", role, "João"); await t.ir("login"); t.p.setEmail("c@example.com"); t.p.setSenha("segredo"); await t.assentar(); t.p.entrar(); t.p.entrar(); await t.assentar();
    assert.deepEqual([n.pedidos.length, n.pedidos[0].url, n.pedidos[0].corpo], [1, "/auth/login", { email: "c@example.com", senha: "segredo" }]); await t.responder(200, c); if (role === "cliente") await t.responder(200, { agendamento: null });
    assert.deepEqual([n.sessao().token, n.sessao().usuario, n.rotas, t.p.entrando, n.dados.get("barberflow_last_login")], [c.access_token, c.user, [rota], false, "email"]);
  });
  await caso("mensagens do backend", async () => { for (const [corpo, texto] of [[{ detail: "Email ou senha inválidos" }, "Email ou senha inválidos"], [{}, "E-mail ou senha inválidos."], [{ detail: [{ msg: "a" }, { msg: "b" }] }, "a, b"]]) { const n = navegador(), t = await abrir(n); await t.ir("login"); await entrar(n, t); await t.responder(400, corpo); assert.equal(t.p.msgErro, texto); } });
  await caso("resposta incompleta", async () => { const n = navegador(), t = await abrir(n); await t.ir("login"); await entrar(n, t); await t.responder(200, { access_token: "x" }); assert.deepEqual([n.sessao(), t.p.msgErro], [null, "Resposta de autenticação inválida."]); });
  await caso("iniciado fora da etapa login", async () => { for (const etapa of ["inicio", "cadastro", "recuperar"]) { const n = navegador(), t = await abrir(n); if (etapa !== "inicio") await t.ir(etapa); await entrar(n, t); await t.responder(200, ADM); assert.deepEqual(n.rotas, ["/admin"], etapa); } });
  await caso("Google com senha pendente", async () => { const n = navegador(), t = await abrir(n), c = t.clicar(); await entrar(n, t); await c(); assert.deepEqual([n.google(), ...mensagens(t)], [0, "", "", true], "sem interferir"); await t.responder(200, ADM); assert.deepEqual(n.rotas, ["/admin"]); });
  assert.deepEqual(falhas, []);
});

// INT01.4.1-B3-R2-B (RC-20): o retrato da sessão é lido até três vezes, sem recursão.
test("AS-01 retrato da sessao: ate tres leituras, sem recursao, estados preservados", async () => {
  const { falhas, caso } = coletor(), { retratoDaSessao } = await auth(), { marcarSessao, mudancaDesde } = await import(pathToFileURL(join(SRC, "lib/tentativaLogin.js")));
  const PONTEIRO = "barberflow_sessao_atual", chave = (g) => `barberflow_sessao:${g}`, texto = (g, c = ADM) => JSON.stringify({ geracao: g, token: c.access_token, usuario: c.user });
  // Conta as leituras do ponteiro e deixa mudar o armazenamento entre elas, como faria outra aba.
  const observar = (n, antesDaLeitura = () => {}) => { const ler = localStorage.getItem, o = { ponteiro: 0, total: 0 }; localStorage.getItem = (c) => { o.total++; if (c === PONTEIRO) o.ponteiro++; antesDaLeitura(c, o); return ler(c); }; return o; };
  const publicar = (n, g, c) => { n.dados.set(chave(g), texto(g, c)); n.dados.set(PONTEIRO, g); };
  // Troca a sessão antes da segunda leitura do ponteiro de cada uma das primeiras "vezes" tentativas.
  const trocar = (n, vezes) => observar(n, (c, o) => { if (c === PONTEIRO && o.ponteiro % 2 === 0 && o.ponteiro / 2 <= vezes) publicar(n, `g${o.ponteiro / 2}`); });

  for (const vezes of [0, 1, 2]) await caso(`${vezes} troca(s) e estabiliza`, async () => { const n = navegador(); publicar(n, "g0"); const o = trocar(n, vezes), r = retratoDaSessao(); assert.deepEqual([r.situacao, r.geracao, r.registro?.geracao, o.ponteiro], ["gravada", `g${vezes}`, `g${vezes}`, 2 * (vezes + 1)]); });
  for (const vezes of [3, 4, 60]) await caso(`${vezes} trocas seguidas`, async () => { const n = navegador(); publicar(n, "g0"); const o = trocar(n, vezes); assert.deepEqual([retratoDaSessao(), o.ponteiro], [{ situacao: "indeterminada", geracao: null }, 6], "para na terceira"); });
  await caso("sem estabilidade, a tentativa fica indeterminada", async () => { const n = navegador(); publicar(n, "g0"); const marca = marcarSessao(); trocar(n, 60); assert.equal(mudancaDesde(marca), "indeterminada"); });
  await caso("ponteiro removido durante a leitura", async () => { const n = navegador(); publicar(n, "g0"); const o = observar(n, (c, x) => { if (c === PONTEIRO && x.ponteiro === 2) n.dados.delete(PONTEIRO); }); assert.deepEqual([retratoDaSessao(), o.ponteiro], [{ situacao: "ausente", geracao: null }, 3]); });
  // Leituras de um retrato: ponteiro, registro, aviso, ponteiro. Falha não é repetida nem vira ausência.
  for (const qual of [1, 2, 3, 4]) await caso(`falha na leitura ${qual}`, async () => { const n = navegador(); publicar(n, "g0"); const o = observar(n, (c, x) => { if (x.total === qual) throw new Error("leitura"); }); assert.deepEqual([retratoDaSessao(), o.total], [{ situacao: "indeterminada", geracao: null }, qual]); });
  await caso("falha depois de uma troca", async () => { const n = navegador(); publicar(n, "g0"); observar(n, (c, x) => { if (x.total === 4) publicar(n, "g1"); if (x.total === 5) throw new Error("leitura"); }); assert.equal(retratoDaSessao().situacao, "indeterminada"); });

  // Situações legítimas, cada uma com um único retrato
  const situacao = (nome, preparar, esperada) => caso(nome, async () => { const n = navegador(); await preparar(n); const o = observar(n); assert.equal(retratoDaSessao().situacao, esperada); assert.ok(o.ponteiro <= 2, "sem repetição"); });
  await situacao("ausente", async () => {}, "ausente");
  await situacao("gravada", async (n) => { await n.outraAba(PREVIA); }, "gravada");
  await situacao("encerrada", async (n) => { await n.outraAba(PREVIA); await sair(n); }, "encerrada");
  await situacao("recusada nesta aba", async (n) => { await n.outraAba(PREVIA); await recusar(n); }, "recusada");
  await situacao("recusada, só pelo aviso", async (n) => { n.dados.set(PONTEIRO, "gx"); n.dados.set("barberflow_aviso_sessao:gx", "recusada"); }, "recusada");
  for (const ruim of ["{", "null", "[]", texto("outra")]) await situacao(`ilegível ${ruim.slice(0, 12)}`, async (n) => { n.dados.set(PONTEIRO, "gx"); n.dados.set(chave("gx"), ruim); }, "ilegivel");

  // Os nove estados avaliados na B3-R1-B, do ponto de vista de um login em curso
  const estado = (nome, antes, durante, esperada) => caso(`estado ${nome}`, async () => { const n = navegador(); await antes(n); const marca = marcarSessao(); await durante(n); assert.equal(mudancaDesde(marca), esperada); });
  const nada = async () => {}, previa = async (n) => { await n.outraAba(PREVIA); };
  await estado("1 nunca houve sessão", nada, nada, "nenhuma");
  await estado("2 anterior ativa", previa, nada, "nenhuma");
  await estado("3 logout", previa, sair, "interrompida");
  await estado("4 recusada por 401", previa, recusar, "nenhuma");
  await estado("5 outra entrou", previa, async (n) => { await n.outraAba(B); }, "outra");
  await estado("6 outra entrou e saiu", previa, async (n) => { await n.outraAba(B); await sair(n); }, "interrompida");
  await estado("7 mesmo JWT, nova geração", previa, previa, "outra");
  await estado("8 falha de leitura", previa, async () => { semLeitura(); }, "indeterminada");
  const incoerente = async (n) => { n.dados.set(PONTEIRO, "gx"); n.dados.set(chave("gx"), JSON.stringify({ geracao: "gx", token: ADM.access_token, usuario: B.user })); };
  await estado("9 incoerente desde antes", incoerente, nada, "nenhuma");
  await estado("9b estragado durante", previa, async (n) => { n.dados.set(chave(n.sessao().geracao), "{"); }, "interrompida");
  assert.deepEqual(falhas, []);
});

// RC-21: com a tentativa interrompida, o aviso D3 vale mais que o erro da resposta.
test("LT-01 tentativa interrompida mostra o aviso D3 com qualquer resposta, nos dois logins", async () => {
  const { falhas, caso } = coletor(), REDE = "Erro ao conectar com o servidor.", SEM_JSON = { toJSON() {} }; // corpo vazio
  const respostas = [["200 válido", [200, ADM], null], ["200 incompleto", [200, { access_token: "x" }], "Resposta de autenticação inválida."], ["401", [401, { detail: "Recusado" }], "Recusado"], ["503", [503, { detail: "Indisponível" }], "Indisponível"], ["rede", null, REDE], ["JSON inválido em 200", [200, SEM_JSON], REDE], ["JSON inválido em 502", [502, SEM_JSON], REDE]];
  const metodos = [["google", "inicio", async (n, t) => t.clicar()()], ["senha", "login", async (n, t) => { t.p.entrar(); return t.assentar(); }]];
  const entrou = ["a", ["/admin"], "", "Login realizado com sucesso!", false], aviso = [null, [], NAO_CONCLUIDO, "", false], final = (n, t) => [n.sessao()?.usuario.id ?? null, n.rotas, ...mensagens(t)];
  const propria = (sessao) => (erro) => (erro === null ? entrou : [sessao, [], erro, "", false]);
  const contextos = [
    ["logout explícito", true, sair, () => aviso],
    ["outra conta entra e sai", false, async (n) => { await n.outraAba(B); await sair(n); }, () => aviso],
    ["outra conta entra sobre a anterior e sai", true, async (n) => { await n.outraAba(B); await sair(n); }, () => aviso],
    ["outra conta entra e é recusada", false, async (n) => { await n.outraAba(B); await recusar(n); }, () => aviso],
    ["outra conta entra e fica", true, async (n) => { await n.outraAba(B); }, () => ["b", [], ...LIMPO]],
    ["anterior recusada por 401", true, recusar, propria(null)],
    ["nada mudou, sem sessão", false, async () => {}, propria(null)],
    ["nada mudou, anterior ativa", true, async () => {}, propria("previa")],
  ];
  for (const [metodo, etapa, iniciar] of metodos) {
    const comecar = async (previa) => { const n = navegador(), t = await abrir(n); if (etapa !== "inicio") await t.ir(etapa); if (previa) await n.outraAba(PREVIA); await iniciar(n, t); assert.equal(n.pedidos.length, 1); return { n, t }; };
    for (const [resposta, r, erro] of respostas) {
      for (const [contexto, previa, mudar, esperado] of contextos) await caso(`${metodo}, ${contexto}, ${resposta}`, async () => {
        const { n, t } = await comecar(previa); await mudar(n); const gravada = n.sessao(); await responderErro(n, t, r); assert.deepEqual(final(n, t), esperado(erro));
        if (contexto === "outra conta entra e fica") assert.deepEqual(n.sessao(), gravada, "sessão posterior intacta");
        if (final(n, t)[1].length) return;
        await iniciar(n, t); assert.deepEqual([n.pedidos.length, ...mensagens(t)], [2, "", "", true], "nova tentativa livre"); await t.responder(200, ADM); assert.deepEqual(final(n, t), entrou, "nova tentativa conclui");
      });
      // Sem leitura não se sabe se houve interrupção: vale o erro da resposta; o sucesso não é publicado.
      await caso(`${metodo}, falha de leitura, ${resposta}`, async () => {
        const { n, t } = await comecar(true), voltar = semLeitura(); try { await responderErro(n, t, r); } finally { voltar(); } assert.deepEqual(final(n, t), ["previa", [], erro ?? NAO_CONCLUIDO, "", false]);
        await iniciar(n, t); await t.responder(200, ADM); assert.deepEqual(final(n, t), entrou, "nova tentativa conclui");
      });
      await caso(`${metodo}, logout e desmontagem, ${resposta}`, async () => { const { n, t } = await comecar(true); await sair(n); t.desmontar(); await responderErro(n, t, r); assert.deepEqual([n.sessao(), n.rotas, t.mudancas.length], [null, [], 0], "sem efeito"); });
    }
  }
  assert.deepEqual(falhas, []);
});

// INT01.4.1-B3-R2-C (RC-22, D6-c): a tentativa do Google começa no clique, e não na chegada da credencial.
// Classes: D defeito reproduzido, N requisito novo, C controle legítimo, L limitação inerente (registrada, não desejada).
test("LG-12 origem da tentativa Google: sessao do primeiro clique de cada botao", async () => {
  const { falhas, caso } = coletor(), ENTRAR = "Login realizado com sucesso!";
  const final = (n, t) => [n.sessao()?.usuario.id ?? null, n.google(), n.rotas.join(), ...mensagens(t)];
  const ENTROU = ["a", 1, "/admin", "", ENTRAR, false], NADA = [null, 0, "", ...LIMPO], CALA = ["b", 0, "", ...LIMPO], AVISA = [null, 0, "", NAO_CONCLUIDO, "", false], AVISA_B = ["b", ...AVISA.slice(1)], SEM = [null, 0, "", SEM_ORIGEM, "", false];
  // Outra aba publica uma sessão; no fim, se ela ainda for a esperada, tem de ser a mesma geração.
  const entra = async (n, c = B) => { n.posterior = { id: c.user.id, geracao: await n.outraAba(c) }; };
  const semEvento = (n, g, c) => { n.dados.set(`barberflow_sessao:${g}`, JSON.stringify({ geracao: g, token: c.access_token, usuario: c.user })); n.dados.set("barberflow_sessao_atual", g); };
  // Conclui a janela e, se ela gerar um pedido, responde.
  const concluir = async (n, t, janela, r = [200, ADM]) => { const antes = n.pedidos.length; await janela(); if (n.pedidos.length > antes) await t.responder(...r); };
  const refazer = (n, t) => concluir(n, t, t.clicar()), semClique = (n, t) => () => entregar(n, t, t.botao.opcoes.state);
  const cenas = [
    ["D", "1 janela aberta, B entra", CALA, async (n, t) => { const j = t.clicar(); await entra(n); await concluir(n, t, j); }],
    ["D", "1 e nova tentativa", ENTROU, async (n, t) => { const j = t.clicar(); await entra(n); await concluir(n, t, j); await refazer(n, t); }],
    ["D", "1b mesmo JWT, outra geração", ["a", 0, "", ...LIMPO], async (n, t) => { const j = t.clicar(); await entra(n, ADM); await concluir(n, t, j); }],
    ["D", "2 B entra e sai", AVISA, async (n, t) => { const j = t.clicar(); await entra(n); await sair(n); await concluir(n, t, j); }],
    ["D", "2 e nova tentativa", ENTROU, async (n, t) => { const j = t.clicar(); await entra(n); await sair(n); await concluir(n, t, j); await refazer(n, t); }],
    ["D", "3 logout com a janela aberta", AVISA, async (n, t) => { await n.outraAba(PREVIA); const j = t.clicar(); await sair(n); await concluir(n, t, j); }],
    ["C", "4 anterior recusada por 401", ENTROU, async (n, t) => { await n.outraAba(PREVIA); const j = t.clicar(); await recusar(n); await concluir(n, t, j); }],
    ["C", "4b recusa entre dois cliques", ENTROU, async (n, t) => { await n.outraAba(PREVIA); t.clicar(); await recusar(n); await refazer(n, t); }],
    ["C", "5 clique novo depois de B", ENTROU, async (n, t) => { await entra(n); await refazer(n, t); }],
    ["C", "6 clique novo depois de logout", ENTROU, async (n, t) => { await n.outraAba(PREVIA); await sair(n); await refazer(n, t); }],
    ["C", "7 redimensiona com a janela aberta", ENTROU, async (n, t) => { const j = t.clicar(); await t.redimensionar(300); await concluir(n, t, j); }],
    ["D", "7b B entra e redimensiona", CALA, async (n, t) => { const j = t.clicar(); await entra(n); await t.redimensionar(300); await concluir(n, t, j); }],
    ["D", "7c redimensiona, B entra, clica de novo, conclui a 1a", AVISA_B, async (n, t) => { const j = t.clicar(); await t.redimensionar(300); await entra(n); t.clicar(); await concluir(n, t, j); }],
    ["C", "8 retorno repetido", ENTROU, async (n, t) => { const j = t.clicar(); await concluir(n, t, j); await j(); await j("outra"); }],
    ["D", "8b retorno repetido depois da recusa", CALA, async (n, t) => { const j = t.clicar(); await entra(n); await j(); await j(); }],
    // Duas janelas do mesmo botão: o retorno não diz qual delas concluiu
    ["D", "9 conclui a de antes de B", AVISA_B, async (n, t) => { const j = t.clicar(); await entra(n); t.clicar(); await concluir(n, t, j); }],
    ["N", "9b conclui a de depois de B", AVISA_B, async (n, t) => { t.clicar(); await entra(n); await refazer(n, t); }],
    ["N", "9b e nova tentativa", ENTROU, async (n, t) => { t.clicar(); await entra(n); await refazer(n, t); await refazer(n, t); }],
    ["D", "9c três cliques, B antes do último", AVISA_B, async (n, t) => { t.clicar(); const j = t.clicar(); await entra(n); t.clicar(); await concluir(n, t, j); }],
    ["C", "9d dois cliques sem mudança", ENTROU, async (n, t) => { t.clicar(); await refazer(n, t); }],
    ["N", "9e B entra e sai entre os cliques", AVISA, async (n, t) => { t.clicar(); await entra(n); await sair(n); await refazer(n, t); }],
    ["D", "10 as duas concluem, na ordem", AVISA_B, async (n, t) => { const a = t.clicar(); await entra(n); const b = t.clicar(); await concluir(n, t, a); await concluir(n, t, b); }],
    ["D", "10b as duas concluem, ordem inversa", AVISA_B, async (n, t) => { const a = t.clicar(); await entra(n); const b = t.clicar(); await concluir(n, t, b); await concluir(n, t, a); }],
    ["N", "10c janela velha conclui durante a nova tentativa", ENTROU, async (n, t) => { const a = t.clicar(); await entra(n); const b = t.clicar(); await b(); assert.equal(t.p.msgErro, NAO_CONCLUIDO); await t.clicar()(); await a(); assert.deepEqual([n.google(), ...mensagens(t)], [1, "", "", true], "tentativa posterior intacta"); await t.responder(200, ADM); }],
    ["N", "11 sem clique", SEM, async (n, t) => { await concluir(n, t, semClique(n, t)); }],
    ["D", "11b sem clique, B ativa", CALA, async (n, t) => { await entra(n); await concluir(n, t, semClique(n, t)); }],
    ["N", "11c clique só no botão anterior", SEM, async (n, t) => { await concluir(n, t, t.clicar(), [503, { detail: "x" }]); n.pedidos.length = 0; await concluir(n, t, semClique(n, t)); }],
    ["N", "11d clique atrasado do botão anterior", SEM, async (n, t) => { const velho = t.botao.opcoes; await t.ir("login"); await t.ir("inicio"); velho.click_listener?.(); await concluir(n, t, semClique(n, t)); }],
    ["N", "11e sem clique e sem leitura", SEM, async (n, t) => { const voltar = semLeitura(); try { await semClique(n, t)(); } finally { voltar(); } }],
    ["C", "11f sem clique, com tentativa em andamento", ENTROU, async (n, t) => { await t.clicar()(); await semClique(n, t)(); assert.deepEqual([n.google(), ...mensagens(t)], [1, "", "", true], "não interfere"); await t.responder(200, ADM); }],
    ...["login", "cadastro", "recuperar"].map((e) => ["C", `12 mudou para ${e}`, NADA, async (n, t) => { const j = t.clicar(); await t.ir(e); await concluir(n, t, j); }]),
    ["C", "12b foi e voltou", NADA, async (n, t) => { const j = t.clicar(); await t.ir("login"); await t.ir("inicio"); await concluir(n, t, j); }],
    ["C", "12c desmontada", NADA, async (n, t) => { const j = t.clicar(); t.desmontar(); await concluir(n, t, j); assert.equal(t.mudancas.length, 0); }],
    ["C", "12d ambígua, foi e voltou", CALA, async (n, t) => { t.clicar(); await entra(n); const j = t.clicar(); await t.ir("login"); await t.ir("inicio"); await concluir(n, t, j); }],
    ["C", "12e ambígua, desmontada", CALA, async (n, t) => { t.clicar(); await entra(n); const j = t.clicar(); t.desmontar(); await concluir(n, t, j); assert.equal(t.mudancas.length, 0); }],
    ["N", "13 leitura falha no clique", AVISA, async (n, t) => { const voltar = semLeitura(); let j; try { j = t.clicar(); } finally { voltar(); } await concluir(n, t, j); }],
    ["N", "13b falha no 1o clique, lê no 2o", AVISA, async (n, t) => { const voltar = semLeitura(); try { t.clicar(); } finally { voltar(); } await refazer(n, t); }],
    ["C", "13c leitura falha no retorno", AVISA, async (n, t) => { const j = t.clicar(), voltar = semLeitura(); try { await j(); } finally { voltar(); } }],
    ["C", "13d e nova tentativa", ENTROU, async (n, t) => { const j = t.clicar(), voltar = semLeitura(); try { await j(); } finally { voltar(); } await refazer(n, t); }],
    ["N", "13e B entra, leitura falha no 2o clique", AVISA_B, async (n, t) => { t.clicar(); await entra(n); const voltar = semLeitura(); let j; try { j = t.clicar(); } finally { voltar(); } await concluir(n, t, j); }],
    ["D", "14 aba suspensa, B entra sem evento", CALA, async (n, t) => { const j = t.clicar(); semEvento(n, "s", B); await concluir(n, t, j); }],
    ["D", "14b aba suspensa, logout sem evento", AVISA, async (n, t) => { await n.outraAba(PREVIA); const j = t.clicar(); n.dados.delete(`barberflow_sessao:${n.sessao().geracao}`); await concluir(n, t, j); }],
    ["N", "14c aba suspensa, ambígua", AVISA_B, async (n, t) => { t.clicar(); semEvento(n, "s", B); await refazer(n, t); }],
    ["C", "15 logout durante o pedido", [null, 1, "", NAO_CONCLUIDO, "", false], async (n, t) => { await n.outraAba(PREVIA); await t.clicar()(); await sair(n); await t.responder(401, { detail: "x" }); }],
    ["C", "15b B entra durante o pedido", ["b", 1, "", ...LIMPO], async (n, t) => { await t.clicar()(); await entra(n); await t.responder(200, ADM); }],
    // D6-c2: com outra sessão ativa, o aviso só cabe se o último clique for posterior a ela
    ["N", "16 ambígua, mas C entra depois do último clique", ["c", 0, "", ...LIMPO], async (n, t) => { t.clicar(); await entra(n); const j = t.clicar(); await entra(n, conta("c")); await concluir(n, t, j); }],
    ["N", "16b dois cliques, B só depois deles", CALA, async (n, t) => { t.clicar(); const j = t.clicar(); await entra(n); await concluir(n, t, j); }],
    ["N", "16c ambígua, B sai depois do último clique", AVISA, async (n, t) => { t.clicar(); await entra(n); const j = t.clicar(); await sair(n); await concluir(n, t, j); }],
    ["C", "17 ambígua, com login por senha em andamento", ["a", 0, "/admin", "", ENTRAR, false], async (n, t) => { t.clicar(); await entra(n); const j = t.clicar(); t.p.entrar(); await t.assentar(); await j(); assert.deepEqual([n.google(), ...mensagens(t)], [0, "", "", true], "não interfere"); await t.responder(200, ADM); }],
    ["C", "18 sem credencial", SEM, async (n, t) => { await t.clicar()(""); }],
    ["N", "18b sem credencial, B entrou depois do clique", CALA, async (n, t) => { const j = t.clicar(); await entra(n); await j(""); }],
    ["C", "18c sem credencial, clique depois de B", ["b", ...SEM.slice(1)], async (n, t) => { await entra(n); await t.clicar()(""); }],
    ["N", "18d sem credencial, ambígua", AVISA_B, async (n, t) => { t.clicar(); await entra(n); await t.clicar()(""); }],
    ["N", "18e sem credencial, logout com a janela aberta", AVISA, async (n, t) => { await n.outraAba(PREVIA); const j = t.clicar(); await sair(n); await j(""); }],
    ["C", "19 StrictMode", ENTROU, async (n, t) => { await t.strictMode(); await refazer(n, t); }],
    // Se o SDK avisar o clique só depois da mudança, a marca nasce errada e nada permite perceber
    ["L", "20 aviso do clique chega depois de B", ENTROU, async (n, t) => { const { state, click_listener } = t.botao.opcoes; await entra(n); click_listener?.(); await concluir(n, t, () => entregar(n, t, state)); }],
  ];
  for (const [classe, nome, criterio, f] of cenas) await caso(`${classe} ${nome}`, async () => {
    const n = navegador(), t = await abrir(n); await f(n, t); assert.deepEqual(final(n, t), criterio);
    if (criterio[1] === 0 && n.posterior?.id === criterio[0]) assert.equal(n.sessao().geracao, n.posterior.geracao, "sessão posterior intacta");
  });
  assert.deepEqual(falhas, []);
});

// INT01.5-A-R2 (OB-27): o último método é só uma indicação na tela. A falha dele não derruba a página nem desfaz um login já
// publicado. A falha ao gravar a sessão continua sendo falha de login. D: defeito reproduzido; C: controle, já valia antes.
const PREFERENCIA = "barberflow_last_login", ERRO_REDE = "Erro ao conectar com o servidor.";
const LOGINS = [["google", "inicio", async (n, t) => t.clicar()()], ["email", "login", async (n, t) => { t.p.entrar(); return t.assentar(); }]];
const semAcesso = () => { const d = Object.getOwnPropertyDescriptor(globalThis, "localStorage"); Object.defineProperty(globalThis, "localStorage", { configurable: true, get() { throw new Error("acesso negado"); } }); return () => Object.defineProperty(globalThis, "localStorage", d); };
const semGravar = (recusada) => { const gravar = localStorage.setItem; localStorage.setItem = (c, v) => { if (recusada(c)) throw new Error("cota"); gravar(c, v); }; return () => { localStorage.setItem = gravar; }; };
const situacao = (n, t) => [n.sessao()?.usuario.id ?? null, n.rotas, ...mensagens(t)];
const ENTROU = ["a", ["/admin"], "", "Login realizado com sucesso!", false];

test("UM-01 ultimo metodo: leitura indisponivel ou sem registro usa o padrao e a pagina abre", async () => {
  const { falhas, caso } = coletor();
  for (const [nome, bloquear] of [["leitura recusada", semLeitura], ["acesso negado", semAcesso]]) await caso(`D ${nome}`, async () => {
    const n = navegador(); n.dados.set(PREFERENCIA, "google"); const liberar = bloquear();
    try {
      const t = await abrir(n); assert.deepEqual([t.p.etapa, t.p.ultimoMetodo, ...mensagens(t)], ["inicio", null, ...LIMPO]);
      for (const etapa of ["cadastro", "recuperar", "login"]) { await t.ir(etapa); assert.equal(t.p.etapa, etapa); }
      t.p.entrar(); await t.assentar(); assert.deepEqual([n.pedidos.length, n.rotas, ...mensagens(t)], [0, [], NAO_CONCLUIDO, "", false], "entrar segue recusado sem leitura"); t.desmontar();
    } finally { liberar(); }
    assert.equal(n.dados.get(PREFERENCIA), "google", "registro intacto");
  });
  for (const [gravado, esperado] of [[undefined, null], ["google", "google"], ["email", "email"], ["outro", null]]) await caso(`C registro ${gravado}`, async () => { const n = navegador(); if (gravado) n.dados.set(PREFERENCIA, gravado); const t = await abrir(n); assert.deepEqual([t.p.ultimoMetodo, ...mensagens(t)], [esperado, ...LIMPO]); });
  assert.deepEqual(falhas, []);
});

test("UM-02 ultimo metodo: gravacao recusada nao desfaz o login publicado", async () => {
  const { falhas, caso } = coletor();
  for (const [metodo, etapa, iniciar] of LOGINS) {
    const comecar = async (anterior) => { const n = navegador(); if (anterior) n.dados.set(PREFERENCIA, anterior); const t = await abrir(n); if (etapa !== "inicio") await t.ir(etapa); return { n, t }; };
    for (const anterior of [undefined, metodo === "google" ? "email" : "google"]) {
      await caso(`D ${metodo}, recusada, registro ${anterior}`, async () => { const { n, t } = await comecar(anterior); semGravar((c) => c === PREFERENCIA); await iniciar(n, t); await t.responder(200, ADM); assert.deepEqual([...situacao(n, t), n.pedidos.length, n.dados.get(PREFERENCIA)], [...ENTROU, 1, anterior]); });
      await caso(`C ${metodo}, gravada, registro ${anterior}`, async () => { const { n, t } = await comecar(anterior); await iniciar(n, t); await t.responder(200, ADM); assert.deepEqual([...situacao(n, t), n.pedidos.length, n.dados.get(PREFERENCIA), t.p.ultimoMetodo], [...ENTROU, 1, metodo, metodo]); });
    }
    await caso(`D ${metodo}, recusada, cliente segue para a agenda`, async () => { const { n, t } = await comecar(); semGravar((c) => c === PREFERENCIA); await iniciar(n, t); await t.responder(200, A); assert.equal(n.pedidos.at(-1).url, "/agendamentos/meu-agendamento"); await t.responder(200, { agendamento: null }); assert.deepEqual([n.sessao().usuario.id, n.rotas, t.p.msgErro, n.pedidos.length], ["a", ["/agenda"], "", 2]); });
    await caso(`C ${metodo}, recusada, outra sessão entra antes`, async () => { const { n, t } = await comecar(); semGravar((c) => c === PREFERENCIA); await iniciar(n, t); await n.outraAba(B); await t.responder(200, ADM); assert.deepEqual(situacao(n, t), ["b", [], ...LIMPO]); });
    await caso(`C ${metodo}, recusada, logout antes`, async () => { const { n, t } = await comecar(); await n.outraAba(PREVIA); semGravar((c) => c === PREFERENCIA); await iniciar(n, t); await sair(n); await t.responder(200, ADM); assert.deepEqual(situacao(n, t), [null, [], NAO_CONCLUIDO, "", false]); });
  }
  assert.deepEqual(falhas, []);
});

test("UM-03 falha ao gravar a sessao continua sendo falha de login", async () => {
  const { falhas, caso } = coletor();
  const recusas = [["registro", (c) => c.startsWith("barberflow_sessao:")], ["ponteiro", (c) => c === "barberflow_sessao_atual"], ["tudo", () => true]];
  for (const [metodo, etapa, iniciar] of LOGINS) for (const [nome, recusada] of recusas) for (const previa of [false, true]) await caso(`C ${metodo}, ${nome}${previa ? ", sobre a anterior" : ""}`, async () => {
    const n = navegador(), t = await abrir(n); if (etapa !== "inicio") await t.ir(etapa); if (previa) await n.outraAba(PREVIA); const antes = n.sessao(), registros = [...n.dados];
    await iniciar(n, t); const liberar = semGravar(recusada); await t.responder(200, ADM); liberar();
    assert.deepEqual(situacao(n, t), [previa ? "previa" : null, [], ERRO_REDE, "", false]); assert.deepEqual([n.sessao(), [...n.dados]], [antes, registros], "armazenamento como antes, sem indicação do método");
    await iniciar(n, t); await t.responder(200, ADM); assert.deepEqual([...situacao(n, t), n.dados.get(PREFERENCIA)], [...ENTROU, metodo], "nova tentativa conclui");
  });
  assert.deepEqual(falhas, []);
});
