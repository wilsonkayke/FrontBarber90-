// INT01.4.1-B4 (PC-06, opção 2): etapas do login no histórico do navegador.
// Executa o corpo real das páginas com React, rede, SDK e histórico simulados. O histórico segue o do navegador (popstate
// depois da mudança, sem cancelamento) e a cópia de dados internos que o Next 16.5.3 faz. Não é prova de navegador.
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
  const dados = new Map(), pedidos = [], rotas = [], alertas = [], h = { pos: 1, gravacoes: [], falhar: false, entradas: [anterior, caminho].map((c) => ({ state: structuredClone(NEXT), url: SITE + c })) };
  const loja = globalThis.localStorage = { getItem: (c) => dados.get(c) ?? null, setItem: (c, v) => { dados.set(c, String(v)); }, removeItem: (c) => { dados.delete(c); } };
  const sdk = { callback: null }, aqui = () => new URL(h.entradas[h.pos].url);
  const interno = (d) => { d ??= {}; const s = h.entradas[h.pos].state; if (s?.__NA) d.__NA = true; if (s?.__PRIVATE_NEXTJS_INTERNALS_TREE) d.__PRIVATE_NEXTJS_INTERNALS_TREE = s.__PRIVATE_NEXTJS_INTERNALS_TREE; return structuredClone(d); };
  const gravar = (tipo, d, url) => { if (h.falhar) throw new DOMException("limite", "SecurityError"); h.gravacoes.push({ tipo, dados: structuredClone(d), url: String(url) }); return { state: interno(d), url: new URL(url, aqui()).toString() }; };
  const janela = globalThis.window = Object.assign(new EventTarget(), { localStorage: loja, ouvintes: 0,
    addEventListener(...a) { janela.ouvintes++; EventTarget.prototype.addEventListener.apply(janela, a); }, removeEventListener(...a) { janela.ouvintes--; EventTarget.prototype.removeEventListener.apply(janela, a); },
    location: { get href() { return aqui().href; }, get search() { return aqui().search; }, get pathname() { return aqui().pathname; }, reload() { throw new Error("recarga"); } },
    history: { get state() { return structuredClone(h.entradas[h.pos].state); }, get length() { return h.entradas.length; },
      pushState(d, _, url) { const e = gravar("push", d, url); h.entradas.length = h.pos + 1; h.entradas.push(e); h.pos++; }, replaceState(d, _, url) { h.entradas[h.pos] = gravar("replace", d, url); },
      go(d) { setImmediate(() => { if (!h.entradas[h.pos + d]) return; h.pos += d; janela.dispatchEvent(Object.assign(new Event("popstate"), { state: h.entradas[h.pos].state })); }); }, back() { this.go(-1); }, forward() { this.go(1); } },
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
  const componente = new Function(...Object.keys(amb), `${codigo.slice(inicio, fim).replace("export default function", "return function")}\n  return { ${nomes.join(", ")}, ir: alterarEtapa };\n}`)(...Object.values(amb));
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
const L = "/login", E = (e) => `/login?etapa=${e}`;

test("LC-01 etapas no historico: Voltar e Avancar percorrem uma etapa por vez", async () => {
  const { falhas, caso } = coletor();
  for (const ultima of ["recuperar", "cadastro"]) await caso(`início, login, ${ultima}`, async () => {
    const n = navegador(), t = await abrir(n); await t.ir("login", ultima); assert.deepEqual(n.trajeto(), ["/cortes", L, E("login"), E(ultima)]);
    await t.preencher(); await t.voltar(); assert.deepEqual([...tela(t), t.p.senha, t.p.confirmarSenha], ["login", "", "", "", ""], "etapa anterior, senhas vazias");
    await t.voltar(); assert.equal(t.p.etapa, "inicio"); await t.avancar(); assert.equal(t.p.etapa, "login"); await t.avancar(); assert.equal(t.p.etapa, ultima);
    assert.deepEqual([n.trajeto().length, n.pedidos.length, n.rotas.length], [4, 0, 0], "navegar não grava nem envia");
  });
  await caso("sai da página normalmente", async () => { const n = navegador(), t = await abrir(n); await t.ir("login"); await t.voltar(2); assert.equal(n.janela.location.pathname, "/cortes"); assert.equal(t.p.etapa, "inicio"); assert.equal(n.h.gravacoes.length, 1, "nada é regravado"); });
  await caso("mensagem de uma etapa não passa para outra", async () => { const n = navegador(), t = await abrir(n); await t.ir("login"); await t.fazer("entrar"); await t.responder([400, { detail: "Email ou senha inválidos" }]); assert.equal(t.p.msgErro, "Email ou senha inválidos"); await t.voltar(); assert.deepEqual(tela(t), ["inicio", "", ""]); });
  assert.deepEqual(falhas, []);
});

test("LC-02 cadastro concluido: entrada substituida, sem volta ao formulario", async () => {
  const { falhas, caso } = coletor(), CRIADA = "Conta criada com sucesso! Entre para continuar.";
  await caso("substitui", async () => {
    const n = navegador(), t = await abrir(n); await t.ir("login", "cadastro"); const antes = n.trajeto().length; await t.fazer("cadastrar"); await t.responder([200]);
    assert.deepEqual([...tela(t), n.trajeto().length], ["login", "", CRIADA, antes]); assert.equal(n.trajeto().includes(E("cadastro")), false);
    for (const passo of ["voltar", "voltar", "avancar", "avancar", "avancar"]) { await t[passo](); assert.notEqual(t.p.etapa, "cadastro"); } assert.equal(n.pedidos.length, 1, "sem reenvio"); livre(t);
  });
  await caso("recusado: continua no formulário", async () => { const n = navegador(), t = await abrir(n); await t.ir("login", "cadastro"); await t.fazer("cadastrar"); await t.responder([400, { detail: "x" }]); assert.deepEqual([...tela(t), n.trajeto().at(-1)], ["cadastro", "x", "", E("cadastro")]); });
  assert.deepEqual(falhas, []);
});

test("LC-03 raiz: substitui a entrada e nao prende o Voltar", async () => {
  const codigo = ler(RAIZ), n = navegador("/"), corpo = codigo.slice(codigo.indexOf("export default function"), codigo.indexOf("\n  return <p")).replace("export default function", "return function");
  const mover = { push: (r) => n.janela.history.pushState(null, "", r), replace: (r) => n.janela.history.replaceState(null, "", r) }, efeitos = [];
  new Function("useRouter", "useEffect", `${corpo}\n}`)(() => mover, (f) => efeitos.push(f))(); for (const f of efeitos) f();
  assert.deepEqual(n.trajeto(), ["/cortes", L], "a raiz não fica no histórico");
  const t = await abrir(n); await t.ir("login"); await t.voltar(2); assert.equal(n.janela.location.pathname, "/cortes");
});

test("LC-04 transicoes repetidas e Voltar da interface: sem entradas duplicadas", async () => {
  const { falhas, caso } = coletor();
  await caso("Voltar da interface usa a entrada existente", async () => {
    const n = navegador(), t = await abrir(n); for (let k = 0; k < 5; k++) { await t.ir("login", "recuperar", "login", "cadastro", "login", "inicio"); assert.deepEqual([t.p.etapa, n.janela.location.search, n.h.pos], ["inicio", "", 1], `volta ${k}`); }
    assert.ok(n.trajeto().length <= 4, `cresceu: ${n.trajeto()}`); await t.voltar(); assert.equal(n.janela.location.pathname, "/cortes", "um Voltar sai");
  });
  await caso("mesma etapa", async () => { const n = navegador(), t = await abrir(n); await t.ir("login", "login", "login"); assert.equal(n.trajeto().length, 3); });
  for (const etapa of ["cadastro", "recuperar"]) await caso(`aberta direto em ${etapa}`, async () => {
    const n = navegador(E(etapa)), t = await abrir(n); assert.equal(t.p.etapa, etapa); await t.ir("login", "inicio"); assert.deepEqual([n.trajeto(), t.p.etapa], [["/cortes", L], "inicio"], "sobe sem sair e sem somar"); await t.voltar(); assert.equal(n.janela.location.pathname, "/cortes");
  });
  await caso("volta pelo histórico e segue outro caminho", async () => { const n = navegador(), t = await abrir(n); await t.ir("login", "recuperar"); await t.voltar(); await t.ir("cadastro"); assert.deepEqual(n.trajeto(), ["/cortes", L, E("login"), E("cadastro")]); });
  await caso("navegador recusa gravar", async () => { const n = navegador(), t = await abrir(n); n.h.falhar = true; await t.ir("login"); assert.equal(t.p.etapa, "login", "a etapa muda mesmo assim"); n.h.falhar = false; await t.ir("recuperar"); assert.equal(t.p.etapa, "recuperar"); });
  assert.deepEqual(falhas, []);
});

test("LC-05 entradas invalidas ou externas, montagem e limpeza", async () => {
  const { falhas, caso } = coletor(), ir = async (n, t, url, state = null) => { n.h.entradas[n.h.pos + 1] = { state, url: SITE + url }; await t.avancar(); };
  for (const url of [E("xyz"), E("admin"), E("toString"), E("__proto__"), E(""), "/login?etapa=LOGIN", "/login?outra=1"]) {
    await caso(`popstate ${url}`, async () => { const n = navegador(), t = await abrir(n); await t.ir("login"); await ir(n, t, url); assert.deepEqual(tela(t), ["inicio", "", ""]); });
    await caso(`abertura ${url}`, async () => { const n = navegador(url), t = await abrir(n); assert.equal(t.p.etapa, "inicio"); });
  }
  for (const state of [null, "texto", 7, { etapaAnterior: "admin" }, { etapa: "cadastro", senha: "x" }]) await caso(`estado alheio ${JSON.stringify(state)}`, async () => { const n = navegador(), t = await abrir(n); await ir(n, t, E("login"), state); assert.equal(t.p.etapa, "login", "vale a URL"); await t.ir("inicio"); assert.deepEqual([t.p.etapa, n.janela.location.pathname], ["inicio", L]); });
  await caso("outra página", async () => { const n = navegador(), t = await abrir(n); await t.ir("login"); await t.preencher(); await ir(n, t, "/admin?etapa=cadastro"); assert.deepEqual([t.p.etapa, t.p.senha], ["login", "segredo1"], "a tela de login não reage"); });
  await caso("âncora", async () => { const n = navegador(), t = await abrir(n); await t.ir("login"); await t.preencher(); await ir(n, t, `${E("login")}#x`); assert.deepEqual([t.p.etapa, t.p.senha], ["login", "segredo1"]); });
  await caso("StrictMode e desmontagem", async () => { const n = navegador(), t = await abrir(n), antes = n.janela.ouvintes; await t.strictMode(); assert.equal(n.janela.ouvintes, antes, "sem ouvinte duplicado"); await t.ir("login"); await t.voltar(); assert.equal(t.p.etapa, "inicio"); t.desmontar(); assert.equal(n.janela.ouvintes, 0); await t.avancar(); assert.equal(t.mudancas.length, 0); });
  await caso("remontagem lê a URL", async () => { const n = navegador(), v = await abrir(n); await v.ir("login", "recuperar"); v.desmontar(); const t = await abrir(n); assert.deepEqual([t.p.etapa, n.trajeto().length], ["recuperar", 4]); await t.voltar(); assert.equal(t.p.etapa, "login"); });
  assert.deepEqual(falhas, []);
});

// Voltar e Avançar durante um pedido: a tela acompanha o histórico e a resposta não vale para a nova visita.
test("LC-06 operacoes pendentes: resposta de visita encerrada nao tem efeito", async () => {
  const { falhas, caso } = coletor();
  const respostas = [["200", [200, ADM]], ["200 cliente", [200, CLI]], ["401", [401, { detail: "x" }]], ["503", [503, { detail: "x" }]], ["rede", null]];
  const operacoes = [["login", ["login"], (t) => t.fazer("entrar"), "entrando", "inicio"], ["cadastro", ["login", "cadastro"], (t) => t.fazer("cadastrar"), "cadastrando", "login"]];
  for (const [nome, caminho, iniciar, trava, destino] of operacoes) for (const [resposta, r] of respostas) for (const retorna of [false, true]) await caso(`${nome}, ${retorna ? "sai e retorna" : "sai"}, ${resposta}`, async () => {
    const n = navegador(), t = await abrir(n); await t.ir(...caminho); await iniciar(t); assert.equal(t.p[trava], true); await t.voltar(); assert.equal(t.p.etapa, destino, "não prende"); if (retorna) await t.avancar();
    const etapa = retorna ? caminho.at(-1) : destino, trajeto = n.trajeto(); assert.equal(t.p.etapa, etapa); t.p.setSenha("nova-senha"); await t.assentar();
    await t.responder(r); assert.deepEqual([...tela(t), t.p.senha], [etapa, "", nome === "cadastro" && r?.[0] === 200 ? "Seu cadastro foi concluído. Você já pode entrar com sua conta." : "", "nova-senha"], "nova visita intacta"); assert.deepEqual([n.sessao(), n.rotas, n.trajeto(), n.pedidos.length], [null, [], trajeto, 1]); livre(t);
    if (nome === "login" && retorna) { await t.fazer("entrar"); await t.responder([200, ADM]); assert.deepEqual([n.sessao().usuario.id, n.rotas], ["a", ["/admin"]], "nova tentativa livre"); }
  });
  await caso("interface continua travada durante o pedido", async () => { const n = navegador(), t = await abrir(n); await t.ir("login"); await t.fazer("entrar"); await t.ir("inicio"); assert.deepEqual([t.p.etapa, n.trajeto().length], ["login", 3]); await t.voltar(); await t.ir("login"); assert.equal(t.p.etapa, "inicio"); t.p.entrar(); await t.assentar(); assert.equal(n.pedidos.length, 1, "um pedido por vez"); await t.responder(null); await t.ir("login"); assert.equal(t.p.etapa, "login"); });
  await caso("sai da página durante o cadastro", async () => { const n = navegador(E("cadastro")), t = await abrir(n); await t.fazer("cadastrar"); n.janela.history.back(); await folga(); t.desmontar(); const trajeto = n.trajeto(); await t.responder([200]); assert.deepEqual([n.trajeto(), t.mudancas.length], [trajeto, 0], "não regrava a URL de outra página"); });
  await caso("consulta posterior ao login", async () => { const n = navegador(), t = await abrir(n); await t.ir("login"); await t.fazer("entrar"); await t.responder([200, CLI]); assert.equal(n.pedidos.at(-1).url, "/agendamentos/meu-agendamento"); await t.voltar(); await t.responder([200, { agendamento: null }]); assert.deepEqual([n.sessao().usuario.id, n.rotas, ...tela(t)], ["c", [], "inicio", "", ""], "sessão mantida, sem navegação tardia"); livre(t); });
  assert.deepEqual(falhas, []);
});

test("LC-07 recuperacao pendente, saida e retorno pelo historico; Retry-After preservado", async () => {
  const { falhas, caso } = coletor(), POR_IP = [429, { detail: "x" }, { "Retry-After": "3600" }], aviso = (m) => `Muitas solicitações. Tente novamente em cerca de ${m} minutos.`;
  const pronta = async () => { const n = navegador(), t = await abrir(n); await t.ir("login", "recuperar"); await t.fazer("recuperarSenha"); assert.equal(n.pedidos.length, 1); return { n, t }; };
  for (const [nome, r] of [["200", [200]], ["429 sem prazo", [429]], ["503", [503]], ["422", [422]], ["500", [500]], ["rede", null]]) {
    await caso(`${nome}, sai e retorna`, async () => { const { n, t } = await pronta(); await t.voltar(); await t.avancar(); assert.equal(t.p.etapa, "recuperar"); t.p.recuperarSenha(); await t.assentar(); assert.equal(n.pedidos.length, 1, "sem duplicar"); await t.responder(r); assert.deepEqual([...tela(t), t.p.avisoBloqueio], ["recuperar", "", "", ""]); livre(t); await t.fazer("recuperarSenha"); await t.responder([200]); assert.deepEqual([n.pedidos.length, t.p.msgSucesso], [2, GENERICA], "nova solicitação vale"); });
    await caso(`${nome}, sai`, async () => { const { t } = await pronta(); await t.voltar(); await t.responder(r); assert.deepEqual(tela(t), ["login", "", ""]); livre(t); await t.avancar(); assert.deepEqual(tela(t), ["recuperar", "", ""]); });
  }
  for (const retorna of [false, true]) await caso(`429 com prazo${retorna ? ", retorna antes" : ""}`, async () => { const { n, t } = await pronta(); await t.voltar(); if (retorna) await t.avancar(); await t.responder(POR_IP); assert.equal(t.p.msgErro, ""); if (!retorna) await t.avancar(); assert.deepEqual([t.p.etapa, t.p.avisoBloqueio], ["recuperar", aviso(60)], "o limite é real"); await t.fazer("recuperarSenha"); assert.equal(n.pedidos.length, 1); });
  await caso("bloqueio atravessa o histórico", async () => { const { n, t } = await pronta(); await t.responder(POR_IP); await t.voltar(); assert.equal(t.p.msgErro, ""); n.agora += 1800000; await t.avancar(); assert.equal(t.p.avisoBloqueio, aviso(30), "tempo que falta"); await t.voltar(2); n.agora += 1800001; await t.avancar(); await t.avancar(); assert.deepEqual([t.p.etapa, t.p.avisoBloqueio, n.pedidos.length], ["recuperar", "", 1], "liberado, sem envio"); });
  await caso("sem navegação, a resposta aparece", async () => { const { t } = await pronta(); await t.responder([200]); assert.deepEqual(tela(t), ["recuperar", "", GENERICA]); });
  assert.deepEqual(falhas, []);
});

test("LC-08 Google, logout e sessoes posteriores durante a navegacao", async () => {
  const { falhas, caso } = coletor(), { decidirGuarda, lerSessao } = await import(pathToFileURL(join(SRC, "lib/sessao.js")));
  await caso("retorno do Google de visita anterior", async () => { const n = navegador(), t = await abrir(n), j = t.clicar(); await t.ir("login"); await t.voltar(); await j(); assert.deepEqual([n.pedidos.length, ...tela(t)], [0, "inicio", "", ""], "não reabre a tentativa"); await t.clicar()(); assert.equal(n.pedidos.length, 1); await t.responder([200, ADM]); assert.deepEqual(n.rotas, ["/admin"]); });
  await caso("retorno do Google em outra etapa", async () => { const n = navegador(), t = await abrir(n); await t.ir("login"); await t.voltar(); const j = t.clicar(); await t.avancar(); await j(); assert.deepEqual([n.pedidos.length, ...tela(t)], [0, "login", "", ""]); });
  for (const retorna of [false, true]) await caso(`Google pendente${retorna ? ", retorna" : ""}`, async () => { const n = navegador(), t = await abrir(n); await t.ir("login"); await t.voltar(); await t.clicar()(); await t.avancar(); if (retorna) await t.voltar(); await t.responder([200, ADM]); assert.deepEqual([n.sessao(), n.rotas, t.p.msgErro, t.p.msgSucesso], [null, [], "", ""]); livre(t); });
  await caso("logout e Voltar", async () => {
    const n = navegador(); await n.outraAba(ADM); await n.sair(); const t = await abrir(n); await t.ir("login"); await t.voltar(); await t.avancar();
    assert.deepEqual([n.sessao(), n.pedidos.length, n.rotas], [null, 0, []], "nada é restaurado"); for (const area of ["admin", "barbeiro", "agenda", "fila"]) assert.deepEqual(decidirGuarda(area, lerSessao()), { mostrar: false, destino: "/login" }, area);
  });
  for (const [nome, etapas, acao] of [["login", ["login"], "entrar"], ["recuperação", ["login", "recuperar"], "recuperarSenha"], ["cadastro", ["login", "cadastro"], "cadastrar"]]) await caso(`sessão posterior, ${nome}`, async () => { const n = navegador(), t = await abrir(n); await n.outraAba(PREVIA); await t.ir(...etapas); await t.fazer(acao); const s = await n.outraAba(B); await t.voltar(); await t.avancar(); await t.responder([200, ADM]); assert.deepEqual([n.sessao(), n.rotas, ...tela(t)], [s, [], etapas.at(-1), "", ""]); });
  assert.deepEqual(falhas, []);
});

test("LC-09 historico sem dados sensiveis e com os dados internos do Next", async () => {
  const { falhas, caso } = coletor();
  await caso("conteúdo gravado", async () => {
    const n = navegador(), t = await abrir(n); await n.outraAba(PREVIA); await t.preencher(); await t.ir("login"); await t.preencher(); await t.ir("recuperar"); await t.fazer("recuperarSenha"); await t.responder([200]); await t.ir("login", "cadastro"); await t.fazer("cadastrar"); await t.responder([200]); await t.ir("inicio"); await t.clicar()(); await t.responder([200, ADM]);
    assert.ok(n.h.gravacoes.some((g) => g.tipo === "push")); const s = n.sessao();
    for (const g of n.h.gravacoes) { const d = g.dados ?? {}; assert.ok(Object.keys(d).every((c) => c === "etapaAnterior") && [undefined, "inicio", "login"].includes(d.etapaAnterior), JSON.stringify(d)); assert.match(g.url, /^https:\/\/app\.exemplo\.test\/login(\?etapa=(login|cadastro|recuperar))?$/); }
    const tudo = JSON.stringify(n.h.entradas); for (const x of ["segredo1", "pessoa@example.com", "Pessoa Teste", "credencial-google", ADM.access_token, PREVIA.access_token, s.geracao]) assert.equal(tudo.includes(x), false, x);
    for (const e of n.h.entradas) assert.deepEqual([e.state.__NA, e.state.__PRIVATE_NEXTJS_INTERNALS_TREE], [true, NEXT.__PRIVATE_NEXTJS_INTERNALS_TREE], "o Next reconhece a entrada");
  });
  await caso("sem recarga nem dados internos escritos à mão", async () => { for (const f of [PAGINA, RAIZ, "lib/etapasLogin.js"]) assert.doesNotMatch(ler(f), /__NA|__PRIVATE_NEXTJS|location\.(reload|assign|replace)\(|location\.href\s*=|router\.(back|forward|refresh)|onbeforeunload|preventDefault/, f); });
  assert.deepEqual(falhas, []);
});
