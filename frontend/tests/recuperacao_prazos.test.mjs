// INT01.4.1-B2-R1 (RC-13 a RC-15): prazo do bloqueio e respostas atrasadas da recuperação de senha.
// Executa o corpo real da página de login com React, rede e relógio simulados. Não é prova de navegador.
// irDireto() troca a etapa sem alterarEtapa, que hoje recusa a troca com pedido pendente: simula um caminho futuro.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const API = "https://api.exemplo.test", ROTA = "/auth/forgot-password", EMAIL = "pessoa@example.com";
const ler = (arquivo) => readFileSync(join(SRC, arquivo), "utf8").replaceAll("\r\n", "\n");
const PAGINA = "app/login/page.jsx";
const MAXIMO = 2 ** 31 - 1;
const GENERICA = "Se houver uma conta associada a esse e-mail, você receberá as instruções para recuperar sua senha.";
const SEM_PRAZO = "Muitas solicitações. Tente novamente mais tarde.";
const comPrazo = (n) => `Muitas solicitações. Tente novamente em cerca de ${n} ${n === 1 ? "minuto" : "minutos"}.`;
const folga = async () => { for (let i = 0; i < 6; i++) await new Promise(setImmediate); };

async function abrir() {
  const codigo = ler(PAGINA), deps = {}, pedidos = [], timers = new Map(), mudancas = [], vagas = [];
  let agora = 5000, seq = 0, i = 0, sujo = true, efeitos = [], montada = true, saida;
  let agendados = 0, ouvintes = 0;
  const loja = new Map(), janela = Object.assign(new EventTarget(), { location: { search: "?etapa=recuperar", href: "https://app.exemplo.test/login" }, history: { replaceState() {} },
    addEventListener(...a) { ouvintes++; EventTarget.prototype.addEventListener.apply(janela, a); }, removeEventListener(...a) { ouvintes--; EventTarget.prototype.removeEventListener.apply(janela, a); } });
  Object.assign(globalThis, { localStorage: { getItem: (c) => loja.get(c) ?? null, setItem: (c, v) => loja.set(c, v), removeItem: (c) => loja.delete(c) },
    window: janela, document: { getElementById: () => null } });
  for (const [, lista, origem] of codigo.matchAll(/^import \{([^}]*)\} from "(\.[^"]*\/(?:lib|utils)\/[^"]*)";$/gm)) {
    const mod = await import(pathToFileURL(resolve(join(SRC, PAGINA), "..", `${origem}.js`)));
    for (const n of lista.split(",").map((x) => x.trim()).filter(Boolean)) deps[n] = mod[n];
  }
  // O que a página entrega de verdade ao formulário.
  const prop = (nome) => new RegExp(`\\n\\s+${nome}=\\{(.*)\\}\\n`).exec(codigo)?.[1] ?? "undefined";
  const inicio = codigo.indexOf("export default function"), fim = codigo.indexOf("\n  return (\n    <>", inicio); assert.ok(fim > inicio);
  const nomesProps = ["msgErro", "msgSucesso", "recuperando", "recuperacaoBloqueada", "etapa", "setEmail", "setSenha", "setEtapa", "setUsuario", "setConfirmarSenha", "recuperarSenha", "entrar", "cadastrar"];
  const amb = { ...deps, API_URL: API, window: janela,
    useState: (ini) => { const k = i++; vagas[k] ??= { v: typeof ini === "function" ? ini() : ini }; const s = vagas[k]; return [s.v, (n) => { if (!montada) { mudancas.push(k); return; } s.v = typeof n === "function" ? n(s.v) : n; sujo = true; }]; },
    useRef: (v) => (vagas[i] ??= { current: v }, vagas[i++]), useEffect: (f, d) => { efeitos.push({ k: i++, f, d }); }, useRouter: () => ({ replace() {}, push() {} }),
    setTimeout: (f, ms) => { agendados++; timers.set(++seq, { f, em: agora + (ms > MAXIMO ? 0 : ms) }); return seq; }, clearTimeout: (id) => { timers.delete(id); }, setInterval: () => { throw new Error("polling"); }, clearInterval() {},
    performance: { now: () => agora }, alert() {}, console: { log() {}, warn() {}, error() {} },
    fetch: (url, o) => new Promise((ok, falha) => { const p = { url: url.replace(API, ""), corpo: JSON.parse(o?.body ?? "null"), falhar: () => falha(new TypeError("rede")),
      responder: (status, cab = {}, corpo = "{}") => { p.resposta = new Response(corpo, { status, headers: cab }); ok(p.resposta); } }; pedidos.push(p); }) };
  const componente = new Function(...Object.keys(amb), `${codigo.slice(inicio, fim).replace("export default function", "return function")}\n  return { ${nomesProps.map((n) => `${n}: (${prop(n)})`).join(", ")}, irDireto: setEtapa };\n}`)(...Object.values(amb));
  const t = {
    pedidos, timers, mudancas, get p() { return saida; }, recuperacoes: () => pedidos.filter((x) => x.url === ROTA).length,
    async assentar() { for (let v = 0; v < 6; v++) { if (sujo && montada) { sujo = false; i = 0; efeitos = []; saida = componente();
      for (const { k, f, d } of efeitos) { const a = vagas[k]; if (a && d && a.d.length === d.length && d.every((x, j) => Object.is(x, a.d[j]))) continue; a?.limpar?.(); vagas[k] = { d: d ?? [], limpar: f() }; } } await folga(); } return t; },
    async avancar(ms) { const alvo = agora + ms; for (;;) { const x = [...timers].filter(([, y]) => y.em <= alvo).sort((a, b) => a[1].em - b[1].em)[0]; if (!x) break; timers.delete(x[0]); agora = x[1].em; x[1].f(); await t.assentar(); } agora = alvo; return t.assentar(); },
    get agendados() { return agendados; }, get ouvintes() { return ouvintes; },
    dormir(ms) { agora += ms; }, // o relógio anda, os timers não rodam
    async evento(nome) { janela.dispatchEvent(new Event(nome)); return t.assentar(); },
    async dispararTimer() { const [[id, x]] = timers; timers.delete(id); x.f(); return t.assentar(); },
    async irDireto(etapa) { saida.irDireto(etapa); return t.assentar(); },
    async solicitar() { saida.recuperarSenha(); return t.assentar(); },
    async responder(...r) { pedidos.at(-1).responder(...r); return t.assentar(); },
    async ir(etapa) { saida.setEtapa(etapa); return t.assentar(); },
    desmontar() { montada = false; for (const v of vagas) v?.limpar?.(); },
  };
  await t.assentar(); assert.equal(saida.etapa, "recuperar"); saida.setEmail(EMAIL); return t.assentar();
}
const limite = (segundos) => [429, segundos === null ? {} : { "Retry-After": String(segundos) }, JSON.stringify({ detail: "interno-429" })];

const estado = (t) => [t.p.msgErro, t.p.msgSucesso, Boolean(t.p.recuperacaoBloqueada)];
const LIVRE = ["", "", false];
async function bloqueada(segundos) { const t = await abrir(); await t.solicitar(); await t.responder(...limite(segundos)); assert.equal(t.p.recuperacaoBloqueada, true); return t; }

test("LR-06 prazo maior que o limite do timer: respeita o total, sem polling", async () => {
  for (const [dias, agendamentos] of [[30, 2], [60, 3]]) {
    const segundos = dias * 86400, total = segundos * 1000, t = await bloqueada(segundos);
    assert.equal(t.p.msgErro, comPrazo(segundos / 60));
    await t.avancar(MAXIMO); assert.equal(t.p.recuperacaoBloqueada, true, `${dias} dias: o primeiro disparo não libera`); assert.equal(t.timers.size, 1);
    assert.equal(t.p.msgErro, comPrazo(Math.ceil((total - MAXIMO) / 60000)), "aviso com o tempo restante");
    await t.avancar(total - MAXIMO - 1); await t.solicitar(); assert.deepEqual([t.p.recuperacaoBloqueada, t.recuperacoes()], [true, 1], "1 ms antes");
    await t.avancar(1); assert.deepEqual([estado(t), t.timers.size, t.recuperacoes()], [LIVRE, 0, 1], "liberado sem envio");
    assert.ok(t.agendados <= agendamentos + 1, `sem polling: ${t.agendados}`); // +1: a tentativa recusada reagenda
    await t.solicitar(); assert.equal(t.recuperacoes(), 2);
  }
  const maior = await bloqueada(4503599627370); await maior.avancar(MAXIMO); assert.equal(maior.p.recuperacaoBloqueada, true, "maior prazo aceito"); maior.desmontar();
  for (const inseguro of ["4503599627371", "9007199254741", "9007199254740991", "9007199254740993", "9".repeat(400)]) {
    const t = await abrir(); await t.solicitar(); await t.responder(...limite(inseguro));
    assert.deepEqual([estado(t), t.timers.size], [[SEM_PRAZO, "", false], 0], inseguro.slice(0, 20)); await t.solicitar(); assert.equal(t.recuperacoes(), 2, "sem bloqueio indefinido");
  }
  for (const [segundos, minutos] of [[3600, 60], [61, 2], [60, 1], [1, 1]]) { const t = await bloqueada(segundos); assert.deepEqual([t.p.msgErro, t.agendados], [comPrazo(minutos), 1]); await t.avancar(segundos * 1000); assert.deepEqual([estado(t), t.agendados], [LIVRE, 1]); }
  // performance.now() tem frações: (agora + prazo) - agora pode passar do prazo por um resíduo.
  for (const inicio of [536.1, 0.3, 1234.7]) for (const [segundos, minutos] of [[3600, 60], [61, 2], [60, 1], [1, 1]]) {
    const t = await abrir(); t.dormir(inicio); await t.solicitar(); await t.responder(...limite(segundos)); assert.equal(t.p.msgErro, comPrazo(minutos), `${segundos} s, relógio fracionário`);
    await t.avancar(segundos * 1000 - 1); assert.equal(t.p.recuperacaoBloqueada, true); await t.avancar(2); assert.deepEqual(estado(t), LIVRE);
  }
});

test("LR-07 timer atrasado e retomada: vale o prazo, nao o timer", async () => {
  // Cada caso conta suas falhas para que uma não esconda as outras.
  const falhas = [], caso = async (nome, f) => { try { await f(); } catch (e) { falhas.push(`${nome}: ${e.message.split("\n")[0]}`); } };
  await caso("tentativa após o prazo", async () => {
    const t = await bloqueada(3600); t.dormir(3600000); await t.solicitar(); assert.deepEqual([t.recuperacoes(), estado(t), t.p.recuperando], [2, LIVRE, true], "prossegue");
    await t.responder(...limite(60)); assert.deepEqual([t.p.msgErro, t.timers.size], [comPrazo(1), 1], "timer antigo descartado");
    await t.avancar(59999); assert.equal(t.p.recuperacaoBloqueada, true, "bloqueio novo inteiro"); await t.avancar(1); assert.deepEqual([estado(t), t.recuperacoes()], [LIVRE, 2]);
  });
  for (const nome of ["focus", "visibilitychange"]) await caso(nome, async () => {
    const t = await bloqueada(3600); t.dormir(1800000); await t.evento(nome); assert.deepEqual([estado(t), t.timers.size], [[comPrazo(30), "", true], 1], "ainda no prazo");
    t.dormir(1800000); await t.evento(nome); assert.deepEqual([estado(t), t.timers.size, t.recuperacoes()], [LIVRE, 0, 1], "liberado sem envio"); await t.solicitar(); assert.equal(t.recuperacoes(), 2);
  });
  await caso("retorno à etapa", async () => { const t = await bloqueada(3600); await t.ir("login"); t.dormir(3600001); await t.ir("recuperar"); assert.deepEqual([estado(t), t.recuperacoes()], [LIVRE, 1]); });
  await caso("timer atrasado", async () => { const t = await bloqueada(60); t.dormir(500000); await t.dispararTimer(); assert.deepEqual([estado(t), t.timers.size, t.recuperacoes()], [LIVRE, 0, 1]); });
  await caso("timer adiantado", async () => { const t = await bloqueada(60); t.dormir(59999.6); await t.dispararTimer(); assert.deepEqual([t.p.recuperacaoBloqueada, t.timers.size], [true, 1]); await t.avancar(1); assert.deepEqual(estado(t), LIVRE); });
  await caso("sem bloqueio", async () => { const t = await abrir(); await t.solicitar(); await t.responder(503); const antes = estado(t); await t.evento("focus"); assert.deepEqual([estado(t), t.timers.size, t.recuperacoes()], [antes, 0, 1], "foco não apaga outra mensagem"); });
  await caso("desmontagem", async () => { const t = await bloqueada(3600), n = t.ouvintes; assert.ok(n > 0, "há ouvintes de retomada"); t.desmontar(); assert.deepEqual([t.ouvintes, t.timers.size], [0, 0]); t.dormir(3600000); await t.evento("focus"); assert.deepEqual([t.mudancas.length, t.timers.size], [0, 0]); });
  assert.deepEqual(falhas, []);
});

test("LR-08 respostas atrasadas: so afetam a recuperacao", async () => {
  const falhas = [], caso = async (nome, f) => { try { await f(); } catch (e) { falhas.push(`${nome}: ${e.message.split("\n")[0]}`); } };
  const respostas = { 200: [200], "429 com prazo": limite(3600), "429 sem prazo": limite(null), 503: [503], 422: [422], 500: [500], rede: null };
  const entregar = async (t, r) => { if (r) t.pedidos[0].responder(...r); else t.pedidos[0].falhar(); return t.assentar(); };
  for (const [nome, r] of Object.entries(respostas)) {
    const prazo = nome === "429 com prazo";
    for (const etapa of ["login", "cadastro", "inicio"]) await caso(`${nome} em ${etapa}`, async () => {
      const t = await abrir(); await t.solicitar(); await t.irDireto(etapa); await entregar(t, r);
      assert.deepEqual([t.p.etapa, t.p.msgErro, t.p.msgSucesso, t.p.recuperando], [etapa, "", "", false]); assert.equal(Boolean(t.p.recuperacaoBloqueada), prazo);
      t.p.entrar(); await t.assentar(); assert.equal(t.pedidos.at(-1).url, "/auth/login", "login livre"); await t.responder(400, {}, '{"detail":"Email ou senha inválidos"}'); assert.equal(t.p.msgErro, "Email ou senha inválidos");
      await t.ir("recuperar"); assert.deepEqual(estado(t), prazo ? [comPrazo(60), "", true] : LIVRE, "retorno"); await t.solicitar(); assert.equal(t.recuperacoes(), prazo ? 1 : 2);
    });
    await caso(`${nome} após ir e voltar`, async () => { // a tentativa ainda é a única: o resultado é dela
      const t = await abrir(); await t.solicitar(); await t.irDireto("login"); await t.irDireto("recuperar"); await t.solicitar(); assert.equal(t.recuperacoes(), 1, "sem duplicar"); await entregar(t, r);
      assert.equal(t.p.recuperando, false); assert.notDeepEqual([t.p.msgErro, t.p.msgSucesso], ["", ""]);
    });
    await caso(`${nome} após desmontar`, async () => { const t = await abrir(); await t.solicitar(); t.desmontar(); await entregar(t, r); assert.deepEqual([t.mudancas.length, t.timers.size, t.ouvintes], [0, 0, 0]); });
  }
  await caso("duas tentativas em sequência", async () => {
    const t = await abrir(); await t.solicitar(); await t.responder(500); t.p.setEmail("outra@example.com"); await t.assentar(); await t.solicitar();
    assert.deepEqual([estado(t), t.p.recuperando, t.pedidos[1].corpo.email], [LIVRE, true, "outra@example.com"], "mensagem anterior não persiste"); t.pedidos[0].responder(200); await t.assentar(); assert.deepEqual([estado(t), t.p.recuperando], [LIVRE, true]);
    await t.responder(200); assert.deepEqual([estado(t), t.p.recuperando], [["", GENERICA, false], false]);
  });
  await caso("etapa presa pela interface", async () => { const t = await abrir(); await t.solicitar(); await t.ir("login"); assert.equal(t.p.etapa, "recuperar"); });
  assert.match(ler("components/RecuperarSenha/RecuperarSenhaForms.jsx"), /required\s+disabled=\{recuperando\}/, "e-mail fixo durante o pedido");
  assert.deepEqual(falhas, []);
});
