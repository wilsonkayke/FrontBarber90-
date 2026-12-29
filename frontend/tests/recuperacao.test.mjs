// INT01.4.1-B2 (PC-03): respostas da recuperação de senha.
// Executa o corpo real da página de login com React, rede e relógio simulados. Não é prova de navegador.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const API = "https://api.exemplo.test", ROTA = "/auth/forgot-password", EMAIL = "pessoa@example.com";
const ler = (arquivo) => readFileSync(join(SRC, arquivo), "utf8").replaceAll("\r\n", "\n");
const PAGINA = "app/login/page.jsx";
const GENERICA = "Se houver uma conta associada a esse e-mail, você receberá as instruções para recuperar sua senha.";
const SEM_PRAZO = "Muitas solicitações. Tente novamente mais tarde.";
const comPrazo = (n) => `Muitas solicitações. Tente novamente em cerca de ${n} ${n === 1 ? "minuto" : "minutos"}.`;
const folga = async () => { for (let i = 0; i < 6; i++) await new Promise(setImmediate); };

async function abrir() {
  const codigo = ler(PAGINA), deps = {}, pedidos = [], timers = new Map(), mudancas = [], vagas = [];
  let agora = 5000, seq = 0, i = 0, sujo = true, efeitos = [], montada = true, saida;
  const loja = new Map();
  Object.assign(globalThis, { localStorage: { getItem: (c) => loja.get(c) ?? null, setItem: (c, v) => loja.set(c, v), removeItem: (c) => loja.delete(c) },
    window: Object.assign(new EventTarget(), { location: { search: "?etapa=recuperar", href: "https://app.exemplo.test/login" }, history: { replaceState() {} } }), document: { getElementById: () => null } });
  for (const [, lista, origem] of codigo.matchAll(/^import \{([^}]*)\} from "(\.[^"]*\/(?:lib|utils)\/[^"]*)";$/gm)) {
    const mod = await import(pathToFileURL(resolve(join(SRC, PAGINA), "..", `${origem}.js`)));
    for (const n of lista.split(",").map((x) => x.trim()).filter(Boolean)) deps[n] = mod[n];
  }
  // O que a página entrega de verdade ao formulário.
  const prop = (nome) => new RegExp(`\\n\\s+${nome}=\\{(.*)\\}\\n`).exec(codigo)?.[1] ?? "undefined";
  const inicio = codigo.indexOf("export default function"), fim = codigo.indexOf("\n  return (\n    <>", inicio); assert.ok(fim > inicio);
  const nomesProps = ["msgErro", "msgSucesso", "recuperando", "recuperacaoBloqueada", "etapa", "setEmail", "setSenha", "setEtapa", "setUsuario", "setConfirmarSenha", "recuperarSenha", "entrar", "cadastrar"];
  const amb = { ...deps, API_URL: API,
    useState: (ini) => { const k = i++; vagas[k] ??= { v: typeof ini === "function" ? ini() : ini }; const s = vagas[k]; return [s.v, (n) => { if (!montada) { mudancas.push(k); return; } s.v = typeof n === "function" ? n(s.v) : n; sujo = true; }]; },
    useRef: (v) => (vagas[i] ??= { current: v }, vagas[i++]), useEffect: (f, d) => { efeitos.push({ k: i++, f, d }); }, useRouter: () => ({ replace() {}, push() {} }),
    setTimeout: (f, ms) => { timers.set(++seq, { f, em: agora + ms }); return seq; }, clearTimeout: (id) => { timers.delete(id); }, setInterval: () => { throw new Error("polling"); }, clearInterval() {},
    performance: { now: () => agora }, alert() {}, console: { log() {}, warn() {}, error() {} },
    fetch: (url, o) => new Promise((ok, falha) => { const p = { url: url.replace(API, ""), corpo: JSON.parse(o?.body ?? "null"), falhar: () => falha(new TypeError("rede")),
      responder: (status, cab = {}, corpo = "{}") => { p.resposta = new Response(corpo, { status, headers: cab }); ok(p.resposta); } }; pedidos.push(p); }) };
  const componente = new Function(...Object.keys(amb), `${codigo.slice(inicio, fim).replace("export default function", "return function")}\n  return { ${nomesProps.map((n) => `${n}: (${prop(n)})`).join(", ")} };\n}`)(...Object.values(amb));
  const t = {
    pedidos, timers, mudancas, get p() { return saida; }, recuperacoes: () => pedidos.filter((x) => x.url === ROTA).length,
    async assentar() { for (let v = 0; v < 6; v++) { if (sujo && montada) { sujo = false; i = 0; efeitos = []; saida = componente();
      for (const { k, f, d } of efeitos) { const a = vagas[k]; if (a && d && a.d.length === d.length && d.every((x, j) => Object.is(x, a.d[j]))) continue; a?.limpar?.(); vagas[k] = { d: d ?? [], limpar: f() }; } } await folga(); } return t; },
    async avancar(ms) { const alvo = agora + ms; for (;;) { const x = [...timers].filter(([, y]) => y.em <= alvo).sort((a, b) => a[1].em - b[1].em)[0]; if (!x) break; timers.delete(x[0]); agora = x[1].em; x[1].f(); await t.assentar(); } agora = alvo; return t.assentar(); },
    async solicitar() { saida.recuperarSenha(); return t.assentar(); },
    async responder(...r) { pedidos.at(-1).responder(...r); return t.assentar(); },
    async ir(etapa) { saida.setEtapa(etapa); return t.assentar(); },
    desmontar() { montada = false; for (const v of vagas) v?.limpar?.(); },
  };
  await t.assentar(); assert.equal(saida.etapa, "recuperar"); saida.setEmail(EMAIL); return t.assentar();
}
const limite = (segundos) => [429, segundos === null ? {} : { "Retry-After": String(segundos) }, JSON.stringify({ detail: "interno-429" })];

test("LR-01 HTTP 200: sempre a mesma resposta generica", async () => {
  for (const corpo of ['{"msg":"ok"}', '{"msg":"conta Google","existe":true}', '{"limite_email":true}', "não é JSON", ""]) {
    const t = await abrir(); await t.solicitar(); assert.deepEqual([t.pedidos[0].corpo, t.p.recuperando], [{ email: EMAIL }, true]);
    await t.responder(200, { "Retry-After": "3600" }, corpo);
    assert.deepEqual([t.p.msgSucesso, t.p.msgErro, t.p.recuperando], [GENERICA, "", false], corpo); assert.equal(t.pedidos[0].resposta.bodyUsed, false, "corpo não é lido");
    await t.solicitar(); assert.equal(t.recuperacoes(), 2, "nova solicitação legítima");
  }
});

test("LR-02 HTTP 429 com Retry-After: aviso em minutos e bloqueio pelos segundos exatos", async () => {
  for (const [segundos, minutos] of [[3600, 60], [61, 2], [60, 1], [1, 1]]) {
    const t = await abrir(); await t.solicitar(); await t.responder(...limite(segundos));
    assert.deepEqual([t.p.msgErro, t.p.msgSucesso, t.p.recuperando, t.p.recuperacaoBloqueada], [comPrazo(minutos), "", false, true], `${segundos} s`);
    await t.avancar(segundos * 1000 - 1); await t.solicitar(); assert.equal(t.recuperacoes(), 1, `${segundos} s: ainda bloqueado`); assert.equal(t.p.recuperacaoBloqueada, true);
    await t.avancar(1); assert.deepEqual([t.p.recuperacaoBloqueada, t.p.msgErro, t.recuperacoes()], [false, "", 1], `${segundos} s: liberado, sem envio automático`);
    await t.solicitar(); assert.equal(t.recuperacoes(), 2);
  }
});

test("LR-03 HTTP 429 sem prazo utilizavel: nao inventa prazo nem sucesso", async () => {
  const invalidos = [null, "", "abc", "-5", "0", "1.5", "1e3", "+5", "NaN", "Infinity", "10 s", "9".repeat(30)];
  const legitimosForaDoContrato = ["Wed, 21 Oct 2099 07:28:00 GMT"];
  for (const valor of [...invalidos, ...legitimosForaDoContrato]) {
    const t = await abrir(); await t.solicitar(); await t.responder(...limite(valor));
    assert.deepEqual([t.p.msgErro, t.p.msgSucesso, t.p.recuperando, Boolean(t.p.recuperacaoBloqueada), t.timers.size], [SEM_PRAZO, "", false, false, 0], String(valor));
    await t.avancar(3600000); assert.equal(t.recuperacoes(), 1, "sem envio automático"); await t.solicitar(); assert.equal(t.recuperacoes(), 2);
  }
});

test("LR-04 bloqueio temporario, transicoes e concorrencia", async () => {
  const t = await abrir(); t.p.recuperarSenha(); t.p.recuperarSenha(); await t.solicitar(); assert.equal(t.recuperacoes(), 1, "acionamentos repetidos");
  await t.ir("login"); assert.equal(t.p.etapa, "recuperar", "etapa presa durante o pedido");
  await t.responder(...limite(3600)); for (let k = 0; k < 3; k++) await t.solicitar(); assert.equal(t.recuperacoes(), 1);
  t.p.setEmail("outra@example.com"); await t.assentar(); await t.solicitar(); assert.equal(t.recuperacoes(), 1, "limite é por IP: outro e-mail não libera");
  // Login e cadastro seguem livres e sem o aviso da recuperação.
  await t.ir("login"); assert.equal(t.p.msgErro, ""); t.p.setSenha("segredo"); await t.assentar(); t.p.entrar(); await t.assentar(); assert.equal(t.pedidos.at(-1).url, "/auth/login"); await t.responder(400, {}, '{"detail":"Email ou senha inválidos"}'); assert.equal(t.p.msgErro, "Email ou senha inválidos");
  await t.ir("cadastro"); t.p.setUsuario("Pessoa Teste"); t.p.setSenha("segredo"); t.p.setConfirmarSenha("segredo"); await t.assentar(); t.p.cadastrar(); await t.assentar(); assert.equal(t.pedidos.at(-1).url, "/clientes/"); await t.responder(400, {}, '{"detail":"x"}');
  await t.avancar(1800000); await t.ir("recuperar"); assert.deepEqual([t.p.msgErro, t.p.recuperacaoBloqueada], [comPrazo(30), true], "prazo preservado, texto atualizado");
  await t.solicitar(); assert.equal(t.recuperacoes(), 1);
  await t.ir("inicio"); await t.avancar(1800000); assert.equal(t.p.msgErro, ""); await t.ir("recuperar"); assert.deepEqual([t.p.msgErro, t.p.recuperacaoBloqueada, t.recuperacoes()], ["", false, 1], "liberado em outra etapa");
  await t.solicitar(); await t.responder(...limite(60)); assert.deepEqual([t.recuperacoes(), t.p.msgErro, t.timers.size], [2, comPrazo(1), 1], "novo prazo substitui o anterior");
  t.desmontar(); assert.equal(t.timers.size, 0, "timer cancelado ao desmontar");
  for (const resposta of [limite(60), [200], [500], "rede"]) { // resposta depois de fechar a página
    const f = await abrir(); await f.solicitar(); f.desmontar(); if (resposta === "rede") f.pedidos[0].falhar(); else f.pedidos[0].responder(...resposta); await folga();
    assert.equal(f.timers.size, 0, "nenhum timer obsoleto"); assert.ok(f.mudancas.length <= 1, "só a liberação do próprio carregamento");
  }
  assert.match(ler("components/Login/LoginForms.jsx"), /bloqueado=\{recuperacaoBloqueada\}/);
  assert.match(ler("components/RecuperarSenha/RecuperarSenhaForms.jsx"), /type="submit"\s+disabled=\{recuperando \|\| bloqueado\}/);
});

test("LR-05 503, 422, 500 e falha de rede: mensagem propria, sem detalhes, recursos liberados", async () => {
  const falha = "Não foi possível concluir a solicitação no momento. Tente novamente.";
  const casos = [[503, "Serviço temporariamente indisponível. Tente novamente mais tarde."], [422, "Confira o e-mail informado."], [500, falha], [502, falha], ["rede", falha]];
  for (const [caso, texto] of casos) {
    const t = await abrir(); await t.solicitar(); const p = t.pedidos[0];
    if (caso === "rede") { p.falhar(); await t.assentar(); } else await t.responder(caso, { "Retry-After": "60" }, JSON.stringify({ detail: [{ msg: "interno", input: EMAIL }] }));
    assert.deepEqual([t.p.msgErro, t.p.msgSucesso, t.p.recuperando, Boolean(t.p.recuperacaoBloqueada)], [texto, "", false, false], String(caso));
    if (p.resposta) assert.equal(p.resposta.bodyUsed, false, "detalhes do backend não são lidos");
    await t.avancar(3600000); assert.equal(t.recuperacoes(), 1, "sem retentativa automática"); await t.solicitar(); assert.equal(t.recuperacoes(), 2, "nova tentativa legítima"); await t.responder(200); assert.equal(t.p.msgSucesso, GENERICA);
  }
});
