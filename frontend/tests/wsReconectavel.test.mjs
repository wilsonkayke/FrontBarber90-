// A-06: testes do módulo de reconexão com WebSocket, temporizadores e aleatoriedade simulados (node --test).
// Simulação determinística: não abre conexão real nem executa o React.
import test from "node:test";
import assert from "node:assert/strict";
import {
  ATRASOS_MS, TETO_MS, ESTABILIDADE_MS, calcularAtraso, criarConexaoReconectavel,
} from "../src/lib/wsReconectavel.js";

const URL_WS = "wss://api.exemplo.test/ws/barbeiro";
const TOKEN = "TOKEN-SINTETICO-123";

function ambiente({ token = TOKEN, aleatorio = () => 0.5 } = {}) {
  let agora = 0;
  let seq = 0;
  const timers = new Map();
  const sockets = [];
  const avisos = [];
  const recebidas = [];
  let reconexoes = 0;
  const estado = { token, falharConstrutor: 0, falharEnvio: false };

  class FakeWS {
    constructor(url) {
      if (estado.falharConstrutor > 0) {
        estado.falharConstrutor -= 1;
        throw new Error("construtor " + url);
      }
      this.url = url;
      this.enviados = [];
      this.fechamentos = 0;
      this.readyState = 0;
      sockets.push(this);
    }
    send(dado) {
      if (estado.falharEnvio) throw new Error("envio");
      this.enviados.push(dado);
    }
    close() { this.fechamentos += 1; this.readyState = 3; }
    abrir() { this.readyState = 1; this.onopen?.({}); }
    mensagem(dado) { this.onmessage?.({ data: typeof dado === "string" ? dado : JSON.stringify(dado) }); }
    cair(code = 1006) { this.readyState = 3; this.onerror?.({}); this.onclose?.({ code }); }
  }

  const relogio = {
    agendar: (funcao, ms) => { const id = ++seq; timers.set(id, { funcao, em: agora + ms, ms }); return id; },
    cancelar: (id) => { timers.delete(id); },
    avancar(ms) {
      const alvo = agora + ms;
      for (;;) {
        const prox = [...timers.entries()].filter(([, t]) => t.em <= alvo).sort((a, b) => a[1].em - b[1].em || a[0] - b[0])[0];
        if (!prox) break;
        timers.delete(prox[0]);
        agora = prox[1].em;
        prox[1].funcao();
      }
      agora = alvo;
    },
    pendentes: () => [...timers.values()].map((t) => t.ms),
  };

  const criar = (extra = {}) => criarConexaoReconectavel({
    url: URL_WS,
    obterToken: () => estado.token,
    aoReceber: (m) => { recebidas.push(m); },
    aoReconectar: () => { reconexoes += 1; },
    WebSocketImpl: FakeWS,
    agendar: relogio.agendar,
    cancelar: relogio.cancelar,
    aleatorio,
    registrar: { warn: (m) => avisos.push(String(m)) },
    ...extra,
  });

  return { estado, sockets, avisos, recebidas, relogio, criar, get reconexoes() { return reconexoes; }, get agora() { return agora; } };
}

const ultimo = (a) => a.sockets[a.sockets.length - 1];

test("calcularAtraso: sequencia 1,2,4,8,16,30 s sem jitter (r=0.5) e teto mantido", () => {
  assert.deepEqual([1, 2, 3, 4, 5, 6, 7, 20].map((n) => calcularAtraso(n, () => 0.5)), [1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000]);
  assert.deepEqual(ATRASOS_MS, [1000, 2000, 4000, 8000, 16000, 30000]);
});

test("calcularAtraso: extremos do jitter de +-20% e teto absoluto de 30 s depois do jitter", () => {
  assert.equal(calcularAtraso(1, () => 0), 800);
  assert.equal(calcularAtraso(1, () => 1), 1200);
  assert.equal(calcularAtraso(5, () => 0), 12800);
  assert.equal(calcularAtraso(5, () => 1), 19200);
  assert.equal(calcularAtraso(6, () => 0), 24000);
  assert.equal(calcularAtraso(6, () => 1), TETO_MS);
  for (let i = 0; i <= 100; i += 1) {
    for (let n = 1; n <= 10; n += 1) {
      const a = calcularAtraso(n, () => i / 100);
      assert.ok(a <= TETO_MS && a >= 0.8 * ATRASOS_MS[Math.min(n, 6) - 1] - 1, `${n}/${i}`);
    }
  }
});

test("calcularAtraso: aleatorio invalido e tentativa invalida ficam dentro dos limites", () => {
  for (const r of [NaN, -5, 7, Infinity, "x"]) {
    const a = calcularAtraso(6, () => r);
    assert.ok(a >= 24000 && a <= TETO_MS);
  }
  assert.equal(calcularAtraso(1, () => 7), 1200, "aleatorio acima de 1 limitado a 1");
  assert.equal(calcularAtraso(1, () => -5), 800, "aleatorio negativo limitado a 0");
  assert.equal(calcularAtraso(0, () => 0.5), 1000);
  assert.equal(calcularAtraso(-3, () => 0.5), 1000);
});

test("conecta, envia o token so na primeira mensagem e a URL nao contem token", () => {
  const a = ambiente();
  a.criar();
  assert.equal(a.sockets.length, 1);
  assert.equal(a.sockets[0].url, URL_WS);
  assert.equal(a.sockets[0].url.includes(TOKEN), false);
  a.sockets[0].abrir();
  assert.deepEqual(a.sockets[0].enviados, [JSON.stringify({ token: TOKEN })]);
  a.sockets[0].mensagem({ tipo: "novo_agendamento" });
  assert.equal(a.sockets[0].enviados.length, 1);
  assert.deepEqual(a.recebidas, [{ tipo: "novo_agendamento" }]);
});

test("reconecta apos fechamento anormal com backoff crescente e recarrega so nas reaberturas", () => {
  const a = ambiente();
  const c = a.criar();
  a.sockets[0].abrir();
  assert.equal(a.reconexoes, 0);
  const atrasos = [];
  for (let i = 0; i < 7; i += 1) {
    ultimo(a).cair(1006);
    assert.equal(c.estado().reconexaoPendente, true);
    atrasos.push(a.relogio.pendentes().filter((ms) => ms !== ESTABILIDADE_MS)[0]);
    const antes = a.sockets.length;
    a.relogio.avancar(atrasos[i] - 1);
    assert.equal(a.sockets.length, antes, "nao reconecta antes do atraso");
    a.relogio.avancar(1);
    assert.equal(a.sockets.length, antes + 1);
    ultimo(a).abrir();
  }
  assert.deepEqual(atrasos, [1000, 2000, 4000, 8000, 16000, 30000, 30000]);
  assert.equal(a.reconexoes, 7);
});

test("aberturas e quedas sucessivas antes de 10 s nao zeram o contador", () => {
  const a = ambiente();
  const c = a.criar();
  for (let i = 1; i <= 4; i += 1) {
    ultimo(a).abrir();
    a.relogio.avancar(ESTABILIDADE_MS - 1);
    ultimo(a).cair(1006);
    assert.equal(c.estado().tentativas, i);
    assert.equal(c.estado().estabilidadePendente, false);
    a.relogio.avancar(60000);
  }
});

test("estabilidade de 10 s zera o contador (sem provar autenticacao)", () => {
  const a = ambiente();
  const c = a.criar();
  ultimo(a).cair(1006); a.relogio.avancar(1000);
  ultimo(a).cair(1006); a.relogio.avancar(2000);
  assert.equal(c.estado().tentativas, 2);
  ultimo(a).abrir();
  assert.equal(ESTABILIDADE_MS, 10000);
  a.relogio.avancar(9999);
  assert.equal(c.estado().tentativas, 2, "9,999 s ainda nao e estabilidade");
  a.relogio.avancar(1);
  assert.equal(c.estado().tentativas, 0);
  ultimo(a).cair(1006);
  assert.deepEqual(a.relogio.pendentes(), [1000]);
});

test("primeira mensagem valida zera o contador; mensagens invalidas nao", () => {
  const a = ambiente();
  const c = a.criar();
  ultimo(a).cair(1006); a.relogio.avancar(1000);
  ultimo(a).cair(1006); a.relogio.avancar(2000);
  ultimo(a).abrir();
  for (const invalida of ["nao json", "[1]", "null", "42", JSON.stringify({ sem: "tipo" }), JSON.stringify({ tipo: 5 })]) {
    ultimo(a).mensagem(invalida);
  }
  assert.equal(c.estado().tentativas, 2);
  assert.equal(a.recebidas.length, 0);
  ultimo(a).mensagem({ tipo: "cliente_chamado" });
  assert.equal(c.estado().tentativas, 0);
  assert.equal(c.estado().estabilidadePendente, false);
  assert.equal(a.recebidas.length, 1);
});

test("1008 encerra definitivamente, sem timers", () => {
  const a = ambiente();
  const c = a.criar();
  a.sockets[0].abrir();
  a.sockets[0].cair(1008);
  assert.equal(c.estado().ativo, false);
  assert.deepEqual(a.relogio.pendentes(), []);
  a.relogio.avancar(120000);
  assert.equal(a.sockets.length, 1);
});

test("onerror seguido de onclose agenda uma unica reconexao", () => {
  const a = ambiente();
  a.criar();
  a.sockets[0].abrir();
  a.sockets[0].onerror({});
  assert.deepEqual(a.relogio.pendentes(), [ESTABILIDADE_MS]);
  a.sockets[0].onerror({});
  a.sockets[0].onclose({ code: 1006 });
  a.sockets[0].onclose({ code: 1006 });
  assert.deepEqual(a.relogio.pendentes(), [1000]);
});

test("uma unica conexao e no maximo um timer de reconexao", () => {
  const a = ambiente();
  const c = a.criar();
  a.sockets[0].cair(1006);
  a.sockets[0].cair(1006);
  assert.equal(a.relogio.pendentes().length, 1);
  a.relogio.avancar(1000);
  assert.equal(a.sockets.length, 2);
  assert.equal(c.estado().conectado, true);
  assert.equal(c.estado().reconexaoPendente, false);
});

test("eventos atrasados de sockets antigos sao ignorados", () => {
  const a = ambiente();
  a.criar();
  const antigo = a.sockets[0];
  const { onopen, onmessage, onclose, onerror } = antigo;
  antigo.cair(1006);
  a.relogio.avancar(1000);
  const atual = a.sockets[1];
  atual.abrir();
  const pendentes = a.relogio.pendentes();
  onmessage({ data: JSON.stringify({ tipo: "novo_agendamento" }) });
  onopen({});
  onerror({});
  onclose({ code: 1006 });
  onclose({ code: 1008 });
  assert.equal(a.recebidas.length, 0);
  assert.equal(antigo.enviados.length, 0);
  assert.deepEqual(a.relogio.pendentes(), pendentes);
  assert.equal(a.sockets.length, 2);
});

test("StrictMode: montagem, limpeza e nova montagem deixam uma conexao e nenhum timer orfao", () => {
  const a = ambiente();
  const c1 = a.criar();
  const s1 = a.sockets[0];
  const fechar1 = s1.onclose;
  c1.parar();
  const c2 = a.criar();
  fechar1?.({ code: 1006 });
  s1.onclose?.({ code: 1006 });
  assert.equal(s1.fechamentos, 1);
  assert.deepEqual(a.relogio.pendentes(), []);
  a.sockets[1].abrir();
  assert.equal(a.sockets.length, 2);
  assert.equal(c2.estado().conectado, true);
  assert.equal(s1.enviados.length, 0);
});

test("limpeza durante CONNECTING e durante OPEN", () => {
  const a = ambiente();
  const c = a.criar();
  c.parar();
  assert.equal(a.sockets[0].fechamentos, 1);
  a.sockets[0].abrir();
  assert.equal(a.sockets[0].enviados.length, 0);
  const b = ambiente();
  const d = b.criar();
  b.sockets[0].abrir();
  d.parar();
  assert.equal(b.sockets[0].fechamentos, 1);
  assert.deepEqual(b.relogio.pendentes(), []);
  b.relogio.avancar(60000);
  assert.equal(b.sockets.length, 1);
});

test("limpeza com timer de reconexao ou de estabilidade pendente", () => {
  const a = ambiente();
  const c = a.criar();
  a.sockets[0].cair(1006);
  assert.equal(a.relogio.pendentes().length, 1);
  c.parar();
  assert.deepEqual(a.relogio.pendentes(), []);
  a.relogio.avancar(60000);
  assert.equal(a.sockets.length, 1);
  const b = ambiente();
  const d = b.criar();
  b.sockets[0].abrir();
  assert.deepEqual(b.relogio.pendentes(), [ESTABILIDADE_MS]);
  d.parar();
  assert.deepEqual(b.relogio.pendentes(), []);
  d.parar();
});

test("sem token na criacao: nao conecta", () => {
  const a = ambiente({ token: null });
  const c = a.criar();
  assert.equal(a.sockets.length, 0);
  assert.equal(c.estado().ativo, false);
  for (const t of ["", undefined, 0]) {
    const b = ambiente();
    b.estado.token = t;
    b.criar();
    assert.equal(b.sockets.length, 0);
  }
});

test("token removido antes do onopen: nao envia e encerra", () => {
  const a = ambiente();
  const c = a.criar();
  a.estado.token = null;
  a.sockets[0].abrir();
  assert.equal(a.sockets[0].enviados.length, 0);
  assert.equal(a.sockets[0].fechamentos, 1);
  assert.equal(c.estado().ativo, false);
  assert.deepEqual(a.relogio.pendentes(), []);
});

test("token removido antes da reconexao: nao cria socket e encerra", () => {
  const a = ambiente();
  const c = a.criar();
  a.sockets[0].abrir();
  a.sockets[0].cair(1006);
  a.estado.token = null;
  a.relogio.avancar(1000);
  assert.equal(a.sockets.length, 1);
  assert.equal(c.estado().ativo, false);
  assert.deepEqual(a.relogio.pendentes(), []);
});

test("token atualizado e lido no momento do envio", () => {
  const a = ambiente();
  a.criar();
  a.sockets[0].cair(1006);
  a.estado.token = "TOKEN-NOVO";
  a.relogio.avancar(1000);
  a.sockets[1].abrir();
  assert.deepEqual(a.sockets[1].enviados, [JSON.stringify({ token: "TOKEN-NOVO" })]);
});

test("obterToken que lanca excecao equivale a sessao ausente", () => {
  const a = ambiente();
  const c = a.criar({ obterToken: () => { throw new Error("storage"); } });
  assert.equal(a.sockets.length, 0);
  assert.equal(c.estado().ativo, false);
});

test("falha do construtor: agenda reconexao sem socket orfao", () => {
  const a = ambiente();
  a.estado.falharConstrutor = 2;
  const c = a.criar();
  assert.equal(a.sockets.length, 0);
  assert.equal(c.estado().conectado, false);
  assert.deepEqual(a.relogio.pendentes(), [1000]);
  a.relogio.avancar(1000);
  assert.deepEqual(a.relogio.pendentes(), [2000]);
  a.relogio.avancar(2000);
  assert.equal(a.sockets.length, 1);
  assert.deepEqual(a.relogio.pendentes(), []);
});

test("falha do envio inicial: descarta o socket e agenda uma unica reconexao", () => {
  const a = ambiente();
  const c = a.criar();
  a.estado.falharEnvio = true;
  const fechar = a.sockets[0].onclose;
  a.sockets[0].abrir();
  assert.equal(a.sockets[0].fechamentos, 1);
  assert.equal(c.estado().conectado, false);
  assert.deepEqual(a.relogio.pendentes(), [1000]);
  fechar({ code: 1006 });
  assert.deepEqual(a.relogio.pendentes(), [1000]);
  a.estado.falharEnvio = false;
  a.relogio.avancar(1000);
  a.sockets[1].abrir();
  assert.equal(a.sockets[1].enviados.length, 1);
});

test("falhas nos callbacks de atualizacao nao interrompem a conexao nem geram rejeicao nao tratada", async () => {
  const rejeicoes = [];
  const ouvinte = (r) => rejeicoes.push(r);
  process.on("unhandledRejection", ouvinte);
  try {
    const a = ambiente();
    const c = a.criar({
      aoReceber: async () => { throw new Error("falha assincrona"); },
      aoReconectar: () => { throw new Error("falha sincrona"); },
    });
    a.sockets[0].abrir();
    a.sockets[0].mensagem({ tipo: "novo_agendamento" });
    a.sockets[0].cair(1006);
    a.relogio.avancar(1000);
    a.sockets[1].abrir();
    const d = ambiente().criar({ aoReceber: () => { throw new Error("sincrona"); }, aoReconectar: () => Promise.reject(new Error("rejeitada")) });
    await new Promise((r) => setImmediate(r));
    await new Promise((r) => setImmediate(r));
    assert.deepEqual(rejeicoes, []);
    assert.equal(c.estado().conectado, true);
    assert.ok(a.avisos.some((m) => m.includes("falha ao atualizar")));
    d.parar();
  } finally {
    process.off("unhandledRejection", ouvinte);
  }
});

test("atualizacao apos reconexao e chamada uma vez por reabertura", () => {
  const a = ambiente();
  a.criar();
  a.sockets[0].abrir();
  a.sockets[0].abrir();
  assert.equal(a.reconexoes, 0);
  assert.equal(a.sockets[0].enviados.length, 1, "onopen repetido nao reenvia o token");
  a.sockets[0].cair(1006);
  a.relogio.avancar(1000);
  a.sockets[1].abrir();
  assert.equal(a.reconexoes, 1);
});

test("registros nao contem token nem URL", () => {
  const a = ambiente();
  a.estado.falharConstrutor = 1;
  const c = a.criar();
  a.relogio.avancar(1000);
  a.sockets[0].abrir();
  a.sockets[0].onerror({});
  a.sockets[0].cair(1006);
  a.relogio.avancar(2000);
  a.estado.falharEnvio = true;
  a.sockets[1].abrir();
  a.estado.falharEnvio = false;
  a.relogio.avancar(4000);
  a.sockets[2].cair(1008);
  assert.equal(c.estado().ativo, false);
  assert.ok(a.avisos.length >= 4);
  for (const m of a.avisos) {
    assert.equal(m.includes(TOKEN), false);
    assert.equal(m.includes("exemplo.test"), false);
    assert.equal(/wss?:\/\//.test(m), false);
  }
});

test("parametros obrigatorios validados", () => {
  const a = ambiente();
  for (const extra of [{ url: "" }, { obterToken: null }, { aoReceber: 1 }, { WebSocketImpl: undefined }, { agendar: null }, { cancelar: "x" }]) {
    assert.throws(() => a.criar(extra), TypeError);
  }
});
