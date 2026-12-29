// INT01.4.1-B4-R1-B (RC-23, RC-24, RC-27 e RC-28): pedido pendente, cadastro concluído e falhas do histórico.
// Mesmo simulador do historico_login.test.mjs, com três modos de falha das gravações: "excecao", "silencio" (ignora) e "next"
// (exceção, e o Next grava a URL depois). O modo "next" vem da leitura do pacote 16.5.3. Não é prova de navegador.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const API = "https://api.exemplo.test", SITE = "https://app.exemplo.test", PAGINA = "app/login/page.jsx", RAIZ = "app/page.jsx";
process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID = "cliente-de-teste";
const ler = (arquivo) => readFileSync(join(SRC, arquivo), "utf8").replaceAll("\r\n", "\n");
const folga = async () => { for (let i = 0; i < 6; i++) await new Promise(setImmediate); };
const auth = () => import(pathToFileURL(join(SRC, "utils/authStorage.js")));
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString("base64url");
const conta = (id, role = "cliente") => ({ access_token: `${b64({ alg: "HS256" })}.${b64({ id, role })}.x`, user: { id, email: `${id}@example.com`, role, usuario: `Pessoa ${id}` } });
const ADM = conta("a", "admin"), CLI = conta("c"), B = conta("b"), PREVIA = conta("previa");
const GENERICA = "Se houver uma conta associada a esse e-mail, você receberá as instruções para recuperar sua senha.";
const NEXT = { __NA: true, __PRIVATE_NEXTJS_INTERNALS_TREE: { tree: ["", {}], renderedSearch: "" } };

// Um navegador com histórico próprio: antes da página de login há outra página do site.
function navegador(caminho = "/login", anterior = "/cortes") {
  const dados = new Map(), pedidos = [], rotas = [], alertas = [], h = { pos: 1, gravacoes: [], falhar: false, atraso: 1, entradas: [anterior, caminho].map((c) => ({ state: structuredClone(NEXT), url: SITE + c })) };
  const loja = globalThis.localStorage = { getItem: (c) => dados.get(c) ?? null, setItem: (c, v) => { dados.set(c, String(v)); }, removeItem: (c) => { dados.delete(c); } };
  const sdk = { callback: null }, aqui = () => new URL(h.entradas[h.pos].url);
  const interno = (d) => { d ??= {}; const s = h.entradas[h.pos].state; if (s?.__NA) d.__NA = true; if (s?.__PRIVATE_NEXTJS_INTERNALS_TREE) d.__PRIVATE_NEXTJS_INTERNALS_TREE = s.__PRIVATE_NEXTJS_INTERNALS_TREE; return structuredClone(d); };
  const gravar = (tipo, d, url) => { if (h.falhar) { const p = h.pos, alvo = new URL(url, aqui()).toString(); if (h.falhar === "silencio") return null; if (h.falhar === "next") setImmediate(() => { h.entradas[p].url = alvo; }); throw new DOMException("limite", "SecurityError"); } h.gravacoes.push({ tipo, dados: structuredClone(d), url: String(url) }); return { state: interno(d), url: new URL(url, aqui()).toString() }; };
  const janela = globalThis.window = Object.assign(new EventTarget(), { localStorage: loja, ouvintes: 0,
    addEventListener(...a) { janela.ouvintes++; EventTarget.prototype.addEventListener.apply(janela, a); }, removeEventListener(...a) { janela.ouvintes--; EventTarget.prototype.removeEventListener.apply(janela, a); },
    location: { get href() { return aqui().href; }, get search() { return aqui().search; }, get pathname() { return aqui().pathname; }, reload() { throw new Error("recarga"); } },
    history: { get state() { return structuredClone(h.entradas[h.pos].state); }, get length() { return h.entradas.length; },
      pushState(d, _, url) { const e = gravar("push", d, url); if (!e) return; h.entradas.length = h.pos + 1; h.entradas.push(e); h.pos++; }, replaceState(d, _, url) { const e = gravar("replace", d, url); if (e) h.entradas[h.pos] = e; },
      go(d, espera = h.atraso) { setImmediate(() => { if (espera > 1) return this.go(d, espera - 1); if (!h.entradas[h.pos + d]) return; h.pos += d; janela.dispatchEvent(Object.assign(new Event("popstate"), { state: h.entradas[h.pos].state })); }); }, back() { this.go(-1); }, forward() { this.go(1); } },
    google: { accounts: { id: { initialize(o) { sdk.callback = o.callback; }, renderButton(el, o) { el.childElementCount = 1; el.opcoes = o; } } } } });
  const n = { dados, pedidos, rotas, alertas, h, sdk, janela, agora: 5000,
    sessao: () => { const g = dados.get("barberflow_sessao_atual"), t = g && dados.get(`barberflow_sessao:${g}`); return t ? JSON.parse(t) : null; },
    async outraAba(c) { (await auth()).salvarSessao(c.access_token, c.user); return n.sessao(); }, async sair() { (await auth()).encerrarGeracao(n.sessao().geracao); },
    trajeto: () => h.entradas.map((e) => e.url.slice(SITE.length)),
    fetch: (url, o = {}) => new Promise((ok, falha) => pedidos.push({ url: url.replace(API, ""), falhar: () => falha(new TypeError("rede")), responder: (s, c = {}, cab = {}) => ok(new Response(JSON.stringify(c), { status: s, headers: cab })) })) };
  globalThis.fetch = n.fetch;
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
  const amb = { ...deps, API_URL: API, window: n.janela, fetch: n.fetch, alert: (x) => n.alertas.push(x), console: { log() {}, warn() {}, error() {} }, performance: { now: () => n.agora },
    document: { getElementById: (id) => dom?.[id] ?? null }, ResizeObserver: class { observe() {} disconnect() {} }, setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {}, useRouter: () => roteador,
    useState: (ini) => { const k = i++; vagas[k] ??= { v: typeof ini === "function" ? ini() : ini }; const s = vagas[k]; return [s.v, (x) => { if (!montada) { mudancas.push(k); return; } s.v = typeof x === "function" ? x(s.v) : x; sujo = true; }]; },
    useRef: (v) => (vagas[i] ??= { current: v }, vagas[i++]), useEffect: (f, d) => { efeitos.push({ k: i++, f, d }); } };
  const nomes = ["etapa", "senha", "confirmarSenha", "email", "msgErro", "msgSucesso", "entrando", "cadastrando", "recuperando", "avisoBloqueio", "entrar", "cadastrar", "recuperarSenha", "setEmail", "setSenha", "setUsuario", "setConfirmarSenha"];
  const componente = new Function(...Object.keys(amb), `${codigo.slice(inicio, fim).replace("export default function", "return function")}\n  return { ${nomes.join(", ")}, ir: alterarEtapa, pendente: typeof pedidoPendente === "undefined" ? false : pedidoPendente };\n}`)(...Object.values(amb));
  const novoDom = () => ({ googleContainer: { clientWidth: 380 }, googleButton: { childElementCount: 0, opcoes: null, replaceChildren() { this.childElementCount = 0; } } });
  const t = { mudancas, get p() { return saida; },
    async assentar() { for (let v = 0; v < 6; v++) { if (sujo && montada) { sujo = false; i = 0; efeitos = []; saida = componente(); dom = saida.etapa === "inicio" ? dom ?? novoDom() : null;
      const mudaram = efeitos.filter(({ k, d }) => { const a = vagas[k]; return !(a && d && a.d.length === d.length && d.every((x, j) => Object.is(x, a.d[j]))); });
      for (const { k } of mudaram) vagas[k]?.limpar?.(); for (const { k, f, d } of mudaram) vagas[k] = { d: d ?? [], f, limpar: f() }; } await folga(); } return t; },
    async ir(...etapas) { for (const e of etapas) { saida.ir(e); await t.assentar(); } return t; },
    async voltar(vezes = 1) { for (let v = 0; v < vezes; v++) { n.janela.history.back(); await t.assentar(); } return t; }, async avancar() { n.janela.history.forward(); return t.assentar(); },
    async preencher() { saida.setEmail("pessoa@example.com"); saida.setSenha("segredo1"); saida.setConfirmarSenha("segredo1"); saida.setUsuario("Pessoa Teste"); return t.assentar(); },
    async fazer(acao) { await t.preencher(); saida[acao](); return t.assentar(); },
    clicar() { const { state, click_listener } = dom.googleButton.opcoes; click_listener?.(); return async () => { n.sdk.callback({ credential: "credencial-google", state }); return t.assentar(); }; },
    async responder(r) { if (r) n.pedidos.at(-1).responder(...r); else n.pedidos.at(-1).falhar(); return t.assentar(); },
    async strictMode() { const ef = vagas.filter((v) => v?.f); for (const v of ef) v.limpar?.(); for (const v of ef) v.limpar = v.f(); return t.assentar(); },
    desmontar() { montada = false; dom = null; for (const v of vagas) v?.limpar?.(); } };
  return t.assentar();
}
function coletor() { const falhas = []; return { falhas, caso: async (nome, f) => { try { await f(); } catch (e) { falhas.push(`${nome}: ${e.message.split("\n").slice(0, 1)}`); } } }; }
const tela = (t) => [t.p.etapa, t.p.msgErro, t.p.msgSucesso];
const livre = (t) => assert.deepEqual([t.p.entrando, t.p.cadastrando, t.p.recuperando], [false, false, false], "travas soltas");
const L = "/login", FORMULARIO = "components/Login/LoginForms.jsx", E = (e) => `/login?etapa=${e}`;
const AVISO = "Existe uma solicitação em andamento. Aguarde a conclusão para continuar.", CONCLUIDO = "Seu cadastro foi concluído. Você já pode entrar com sua conta.", CRIADA = "Conta criada com sucesso! Entre para continuar.";
const SEM_ENVIO = [0, "", ""];
// O que o formulário faz com o botão do Google, lido do próprio componente.
const inativo = (t) => { const x = /id="googleContainer"\s+inert=\{(.*)\}/.exec(ler(FORMULARIO))[1]; return new Function("entrando", "pedidoPendente", `return ${x};`)(t.p.entrando, t.p.pendente); };
const google = (n) => n.pedidos.filter((p) => p.url === "/auth/google").length;
const semLeitura = () => { const antes = localStorage.getItem; localStorage.getItem = () => { throw new Error("leitura"); }; return () => { localStorage.getItem = antes; }; };
const recusar = async (n) => (await auth()).encerrarSessaoRecusada(n.sessao().geracao);
const OPS = { cadastro: [["login", "cadastro"], "cadastrar", "cadastrando"], recuperacao: [["login", "recuperar"], "recuperarSenha", "recuperando"], login: [["login"], "entrar", "entrando"] };
const iniciar = async (op) => { const n = navegador(), t = await abrir(n); await t.ir(...OPS[op][0]); await t.fazer(OPS[op][1]); assert.equal(t.p[OPS[op][2]], true); return { n, t }; };
const ateOInicio = async (t) => { while (t.p.etapa !== "inicio") { const e = t.p.etapa; await t.voltar(); assert.notEqual(t.p.etapa, e, "o Voltar anda"); } };
const FINAIS = [["sucesso", [200]], ["rejeição", [400, { detail: "x" }]], ["503", [503, { detail: "x" }]], ["rede", null]];

test("LC-10 pedido pendente apos navegar: aviso onde falta explicacao e Google inativo", async () => {
  const { falhas, caso } = coletor(), formulario = ler(FORMULARIO), pagina = ler(PAGINA);
  await caso("ligação com a tela", async () => { assert.ok(new RegExp(`\\{pedidoPendente && \\(\\s*<div\\s+role="status"[^>]*>\\s*${AVISO.replaceAll(".", "\\.")}\\s*</div>`).test(formulario.replace(/\s+/g, " ").replaceAll("> ", ">").replaceAll(" <", "<")) || formulario.includes(AVISO) && /\{pedidoPendente && \(\s*<div\s+role="status"/.test(formulario), "aviso no formulário"); assert.match(pagina, /pedidoPendente=\{pedidoPendente\}/); });
  for (const op of ["cadastro", "recuperacao"]) {
    for (const [nome, r] of FINAIS) await caso(`${op}, ${nome}`, async () => {
      const { n, t } = await iniciar(op), propria = t.p.etapa; assert.equal(t.p.pendente, false, "na própria etapa o botão já explica");
      await t.voltar(); assert.deepEqual([t.p.etapa, t.p.pendente], ["login", true]); t.p.entrar(); await t.assentar(); await t.ir("recuperar", "cadastro", "inicio"); assert.deepEqual([t.p.etapa, n.pedidos.length], ["login", 1], "travas mantidas");
      await t.voltar(); n.agora += 3600000; await t.assentar(); assert.deepEqual([t.p.etapa, t.p.pendente, inativo(t)], ["inicio", true, true], "sem prazo artificial");
      await t.avancar(); await t.avancar(); assert.deepEqual([t.p.etapa, t.p.pendente], [propria, false]); await ateOInicio(t); assert.equal(t.p.pendente, true);
      await t.responder(r); assert.deepEqual([t.p.pendente, inativo(t), t.p.msgErro, n.pedidos.length], [false, false, "", 1], "liberado"); livre(t);
      await t.clicar()(); assert.equal(google(n), 1, "Google livre"); await t.responder([200, ADM]); assert.deepEqual([n.sessao().usuario.id, n.rotas], ["a", ["/admin"]]);
    });
    await caso(`${op}, janela do Google aberta durante a espera`, async () => { // como se o botão inativo falhasse
      const { n, t } = await iniciar(op); await ateOInicio(t); const a = t.clicar(); await a(); assert.deepEqual([google(n), t.p.msgErro, t.p.msgSucesso], SEM_ENVIO, "descartada"); const b = t.clicar(); await t.responder([400, { detail: "x" }]);
      await a(); await b(); assert.deepEqual([google(n), t.p.msgErro, t.p.msgSucesso], SEM_ENVIO, "a reativação não a aproveita"); await t.clicar()(); assert.equal(google(n), 1, "clique novo vale");
    });
    await caso(`${op}, janela da espera, outra sessão e clique novo`, async () => { const { n, t } = await iniciar(op); await ateOInicio(t); const velha = t.clicar(), s = await n.outraAba(B); await t.responder(null); const nova = t.clicar(); await velha(); assert.deepEqual([google(n), n.sessao()], [0, s], "não vale pela marca do clique novo"); await nova(); assert.equal(google(n), 1); });
    await caso(`${op}, janela anterior à desativação`, async () => {
      const n = navegador(), t = await abrir(n), velha = t.clicar(); await t.ir(...OPS[op][0]); await t.fazer(OPS[op][1]); await ateOInicio(t); await velha(); await t.responder(null); await velha(); assert.deepEqual([google(n), n.sessao(), t.p.msgErro, t.p.msgSucesso], [0, null, "", ""]);
    });
    await caso(`${op}, recarrega`, async () => { const { n, t } = await iniciar(op); await t.voltar(); t.desmontar(); const u = await abrir(n); assert.deepEqual([u.p.pendente, u.p.etapa], [false, "login"]); await t.responder([200]); assert.deepEqual([...tela(u), t.mudancas.length], ["login", "", "", 0]); });
  }
  await caso("login: as mensagens próprias bastam", async () => { const { n, t } = await iniciar("login"); await t.voltar(); assert.deepEqual([t.p.etapa, t.p.pendente, inativo(t)], ["inicio", false, true]); assert.match(formulario, /\{entrando && \(\s*<p role="status"[^>]*>\s*Autenticando sua conta/); const b = t.clicar(); await t.avancar(); assert.deepEqual([t.p.etapa, t.p.pendente, t.p.entrando], ["login", false, true]); await t.voltar(); const c = t.clicar(); await t.responder([200, ADM]); await b(); await c(); assert.deepEqual([google(n), n.sessao(), n.rotas], [0, null, []]); });
  for (const metodo of ["login", "google"]) await caso(`${metodo} pendente visto do cadastro`, async () => { const n = navegador(), t = await abrir(n); await t.ir("login", "cadastro"); await t.voltar(); if (metodo === "login") await t.fazer("entrar"); else { await t.voltar(); await t.clicar()(); await t.avancar(); } await t.avancar(); assert.deepEqual([t.p.etapa, t.p.entrando, t.p.pendente], ["cadastro", true, true]); await t.fazer("cadastrar"); assert.equal(n.pedidos.length, 1); await t.responder([401, { detail: "x" }]); assert.deepEqual([t.p.pendente, ...tela(t)], [false, "cadastro", "", ""]); livre(t); });
  await caso("sem pedido, sem aviso", async () => { const n = navegador(), t = await abrir(n); await t.ir("login", "recuperar"); for (const p of ["voltar", "voltar", "avancar"]) { await t[p](); assert.equal(t.p.pendente, false); } });
  await caso("fim na mesma visita não troca o botão", async () => { const n = navegador(), t = await abrir(n); await t.clicar()(); const b = t.clicar(); await t.responder([401, { detail: "x" }]); await b(); assert.equal(google(n), 2, "clique feito na visita vigente continua valendo"); });
  assert.deepEqual(falhas, []);
});

test("LC-11 cadastro aceito depois de sair da etapa: so o aviso", async () => {
  const { falhas, caso } = coletor(), saidas = { "sai": ["login", (t) => t.voltar()], "sai até o início": ["inicio", (t) => t.voltar(2)], "sai e retorna": ["cadastro", async (t) => { await t.voltar(); await t.avancar(); }] };
  for (const [saida, [etapa, sair]] of Object.entries(saidas)) {
    for (const [nome, r] of FINAIS) await caso(`${saida}, ${nome}`, async () => {
      const { n, t } = await iniciar("cadastro"); await sair(t); t.p.setEmail("outro@example.com"); t.p.setSenha("nova-senha"); await t.assentar(); const trajeto = n.trajeto(), pos = n.h.pos, gravacoes = n.h.gravacoes.length;
      await t.responder(r); assert.deepEqual([...tela(t), t.p.email, t.p.senha], [etapa, "", nome === "sucesso" ? CONCLUIDO : "", "outro@example.com", "nova-senha"]);
      assert.deepEqual([n.trajeto(), n.h.pos, n.h.gravacoes.length, n.sessao(), n.rotas, n.pedidos.length, n.alertas], [trajeto, pos, gravacoes, null, [], 1, []], "nenhum outro efeito"); livre(t);
    });
    // Outra aba durante o pedido. Sem ninguém dentro, o aviso continua verdadeiro; com outra sessão ou sem leitura, cala.
    const sessoes = [["outra sessão entra", false, async (n) => { await n.outraAba(B); }, ""], ["outra sessão sobre a anterior", true, async (n) => { await n.outraAba(B); }, ""], ["mesma conta, nova geração", true, async (n) => { await n.outraAba(PREVIA); }, ""], ["logout", true, async (n) => { await n.sair(); }, CONCLUIDO], ["outra entra e sai", false, async (n) => { await n.outraAba(B); await n.sair(); }, CONCLUIDO], ["anterior recusada por 401", true, recusar, CONCLUIDO], ["anterior continua", true, async () => {}, CONCLUIDO]];
    for (const [nome, previa, mudar, texto] of sessoes) await caso(`${saida}, ${nome}`, async () => { const n = navegador(), t = await abrir(n); if (previa) await n.outraAba(PREVIA); await t.ir("login", "cadastro"); await t.fazer("cadastrar"); await sair(t); await mudar(n); const s = n.sessao(); await t.responder([200]); assert.deepEqual([...tela(t), n.sessao(), n.rotas], [etapa, "", texto, s, []]); });
    for (const quando of ["no início", "no fim"]) await caso(`${saida}, leitura falha ${quando}`, async () => { const n = navegador(), t = await abrir(n); await t.ir("login", "cadastro"); let voltar = quando === "no início" ? semLeitura() : null; await t.fazer("cadastrar"); voltar?.(); await sair(t); if (!voltar) voltar = semLeitura(); try { await t.responder([200]); } finally { voltar(); } assert.deepEqual([...tela(t), n.sessao(), n.pedidos.length], [etapa, "", "", null, 1]); livre(t); });
  }
  await caso("desmontada", async () => { const { n, t } = await iniciar("cadastro"); await t.voltar(); t.desmontar(); const trajeto = n.trajeto(); await t.responder([200]); assert.deepEqual([t.mudancas.length, n.trajeto(), n.sessao(), n.rotas], [0, trajeto, null, []]); });
  await caso("outra página", async () => { const { n, t } = await iniciar("cadastro"); await t.voltar(3); assert.equal(n.janela.location.pathname, "/cortes"); t.desmontar(); await t.responder([200]); assert.deepEqual([t.mudancas.length, n.janela.location.pathname], [0, "/cortes"]); });
  await caso("login em seguida", async () => { const { n, t } = await iniciar("cadastro"); await t.voltar(); await t.responder([200]); await t.fazer("entrar"); assert.equal(t.p.msgSucesso, "", "o aviso sai ao tentar entrar"); await t.responder([401, { detail: "Recusado" }]); assert.deepEqual(tela(t), ["login", "Recusado", ""]); await t.fazer("entrar"); await t.responder([200, ADM]); assert.deepEqual([n.sessao().usuario.id, n.rotas], ["a", ["/admin"]]); });
  await caso("quem ficou na etapa vê a mensagem de sempre", async () => { const { t } = await iniciar("cadastro"); await t.responder([200]); assert.deepEqual(tela(t), ["login", "", CRIADA]); });
  assert.deepEqual(falhas, []);
});

test("LC-12 conclusao do cadastro no historico e falhas de gravacao", async () => {
  const { falhas, caso } = coletor(), daUrl = (n) => new URLSearchParams(n.janela.location.search).get("etapa") ?? "inicio", coerente = (n, t) => assert.equal(t.p.etapa, daUrl(n), "tela e URL");
  // popstate antes da tela nova (1) ou depois dela (40)
  for (const atraso of [1, 40]) await caso(`reusa a entrada de login, popstate ${atraso === 1 ? "antes" : "depois"} da tela`, async () => {
    const { n, t } = await iniciar("cadastro"), tamanho = n.trajeto().length; n.h.atraso = atraso; await t.responder([200]); await t.assentar(); await t.assentar(); n.h.atraso = 1;
    assert.deepEqual([...tela(t), t.p.senha, n.h.pos, n.trajeto()], ["login", "", CRIADA, "", 2, ["/cortes", L, E("login"), E("login")]]); assert.equal(n.trajeto().length, tamanho); livre(t);
    await t.voltar(); assert.deepEqual(tela(t), ["inicio", "", ""], "um Voltar basta"); for (let k = 0; k < 4; k++) { await t.avancar(); assert.equal(t.p.etapa, "login"); coerente(n, t); } assert.equal(n.h.pos, 3);
    await t.voltar(3); assert.equal(n.janela.location.pathname, "/cortes", "sai da página"); assert.deepEqual([n.pedidos.length, n.sessao(), n.rotas], [1, null, []]);
  });
  await caso("aberto direto no cadastro", async () => { const n = navegador(E("cadastro")), t = await abrir(n); await t.fazer("cadastrar"); await t.responder([200]); assert.deepEqual([...tela(t), n.trajeto(), n.h.pos], ["login", "", CRIADA, ["/cortes", E("login")], 1], "não sai da página"); await t.voltar(); assert.equal(n.janela.location.pathname, "/cortes"); });
  await caso("depois, o Voltar da tela", async () => { const { n, t } = await iniciar("cadastro"); await t.responder([200]); await t.ir("inicio"); assert.deepEqual([t.p.etapa, n.h.pos], ["inicio", 1]); });
  await caso("conclui e já entra", async () => { const { n, t } = await iniciar("cadastro"); await t.responder([200]); await t.fazer("entrar"); await t.responder([200, ADM]); assert.deepEqual([n.sessao().usuario.id, n.rotas], ["a", ["/admin"]]); });
  for (const modo of ["excecao", "silencio", "next"]) {
    const c = (nome, f) => caso(`${modo}: ${nome}`, async () => { const n = navegador(), t = await abrir(n); await f(n, t, async (...e) => { n.h.falhar = modo; await t.ir(...e); n.h.falhar = false; }); for (const e of n.h.entradas) assert.equal(e.state.__NA, true, "dados do Next"); assert.doesNotMatch(JSON.stringify(n.h.entradas), /segredo1|pessoa@example|Pessoa Teste|credencial-google/); });
    await c("cadastro aceito não vira erro", async (n, t) => { await t.ir("login", "cadastro"); await t.fazer("cadastrar"); n.h.falhar = modo; await t.responder([200]); n.h.falhar = false; assert.deepEqual([...tela(t), n.pedidos.length, n.sessao()], ["login", "", CRIADA, 1, null]); livre(t); await t.fazer("entrar"); assert.equal(n.pedidos.length, 2, "pode entrar"); });
    await c("cadastro rejeitado continua erro", async (n, t) => { await t.ir("login", "cadastro"); await t.fazer("cadastrar"); n.h.falhar = modo; await t.responder(null); assert.deepEqual(tela(t), ["cadastro", "Erro ao conectar com o servidor.", ""]); });
    for (const ultima of ["recuperar", "cadastro"]) await c(`falha, grava ${ultima}, Voltar da tela`, async (n, t, falhando) => { await falhando("login"); await t.ir(ultima); await t.ir("login"); assert.equal(t.p.etapa, "login", "e não o início"); coerente(n, t); await t.ir("inicio"); assert.equal(t.p.etapa, "inicio"); coerente(n, t); });
    await c("falha, grava, Voltar e Avançar do navegador", async (n, t, falhando) => { await falhando("login"); await t.ir("recuperar"); await t.voltar(); coerente(n, t); await t.avancar(); assert.equal(t.p.etapa, "recuperar"); await t.voltar(2); assert.equal(n.janela.location.pathname, "/cortes"); });
    await c("falhas seguidas", async (n, t, falhando) => { for (const e of ["login", "recuperar", "login", "cadastro", "login", "inicio", "login"]) { await falhando(e); assert.equal(t.p.etapa, e); } await t.ir("recuperar"); coerente(n, t); await t.ir("login"); assert.equal(t.p.etapa, "login"); coerente(n, t); await t.voltar(2); assert.equal(n.pedidos.length, 0); });
    await c("recarga", async (n, t, falhando) => { await falhando("login"); t.desmontar(); const u = await abrir(n); coerente(n, u); await u.ir("login"); assert.equal(u.p.etapa, "login"); });
    await c("Google antigo e login", async (n, t, falhando) => { const j = t.clicar(); await falhando("login"); await j(); assert.equal(google(n), 0); await t.fazer("entrar"); await t.responder([200, ADM]); assert.deepEqual([n.sessao().usuario.id, n.rotas], ["a", ["/admin"]]); });
    await c("pedido pendente", async (n, t, falhando) => { await t.ir("login"); await falhando("recuperar"); await t.fazer("recuperarSenha"); await t.voltar(); assert.equal(n.pedidos.length, 1); await t.responder([200]); livre(t); assert.deepEqual([t.p.msgErro, n.sessao(), n.rotas], ["", null, []]); });
    await caso(`${modo}: aberto direto, Voltar da tela falha`, async () => { const n = navegador(E("recuperar")), t = await abrir(n); n.h.falhar = modo; await t.ir("login"); n.h.falhar = false; assert.equal(t.p.etapa, "login"); await t.ir("cadastro"); await t.ir("login"); assert.equal(t.p.etapa, "login"); coerente(n, t); });
  }
  assert.deepEqual(falhas, []);
});
