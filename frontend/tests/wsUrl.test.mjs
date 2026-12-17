// A-05: testes unitários do helper de URL WebSocket (node --test; sem dependências).
import test from "node:test";
import assert from "node:assert/strict";
import { construirUrlWebSocket, API_PADRAO_DESENVOLVIMENTO } from "../src/lib/wsUrl.js";

const DEV = { producao: false, protocoloPagina: "http:" };
const PROD = { producao: true, protocoloPagina: "https:" };
const ok = (r) => { assert.equal(r.ok, true, JSON.stringify(r)); return r.url; };
const erro = (r, codigo) => { assert.equal(r.ok, false); assert.equal(r.erro, codigo); assert.equal("url" in r, false); };

test("http -> ws e https -> wss", () => {
  assert.equal(ok(construirUrlWebSocket("http://api.local", "/ws/admin", DEV)), "ws://api.local/ws/admin");
  assert.equal(ok(construirUrlWebSocket("https://api.exemplo.test", "/ws/admin", PROD)), "wss://api.exemplo.test/ws/admin");
  assert.equal(ok(construirUrlWebSocket("HTTPS://API.EXEMPLO.TEST", "/ws/admin", PROD)), "wss://api.exemplo.test/ws/admin");
});

test("portas explicitas preservadas (e porta padrao omitida pelo URL)", () => {
  assert.equal(ok(construirUrlWebSocket("http://127.0.0.1:8010", "/ws/admin", DEV)), "ws://127.0.0.1:8010/ws/admin");
  assert.equal(ok(construirUrlWebSocket("https://api.exemplo.test:8443", "/ws/admin", PROD)), "wss://api.exemplo.test:8443/ws/admin");
  assert.equal(ok(construirUrlWebSocket("http://[::1]:8000", "/ws/admin", DEV)), "ws://[::1]:8000/ws/admin");
  assert.equal(ok(construirUrlWebSocket("https://api.exemplo.test:443", "/ws/admin", PROD)), "wss://api.exemplo.test/ws/admin");
});

test("prefixo de caminho preservado; uma ou varias barras finais normalizadas", () => {
  for (const base of ["https://h.test/api", "https://h.test/api/", "https://h.test/api///"]) {
    assert.equal(ok(construirUrlWebSocket(base, "/ws/admin", PROD)), "wss://h.test/api/ws/admin");
  }
  for (const base of ["https://h.test", "https://h.test/", "https://h.test//"]) {
    assert.equal(ok(construirUrlWebSocket(base, "/ws/admin", PROD)), "wss://h.test/ws/admin");
  }
  assert.equal(ok(construirUrlWebSocket("https://h.test/a/b/", "/ws/admin", PROD)), "wss://h.test/a/b/ws/admin");
  assert.equal(ok(construirUrlWebSocket("  https://h.test/api/  ", "/ws/admin", PROD)), "wss://h.test/api/ws/admin");
});

test("configuracao ausente, vazia ou so espacos: fallback so em desenvolvimento", () => {
  for (const v of [undefined, null, "", "   ", "\t\n"]) {
    assert.equal(ok(construirUrlWebSocket(v, "/ws/admin", DEV)), "ws://localhost:8000/ws/admin");
    erro(construirUrlWebSocket(v, "/ws/admin", PROD), "configuracao_ausente");
    erro(construirUrlWebSocket(v, "/ws/admin", { protocoloPagina: "https:" }), "configuracao_ausente"); // producao indefinida = producao
  }
  assert.equal(API_PADRAO_DESENVOLVIMENTO, "http://localhost:8000");
});

test("fallback de desenvolvimento em pagina https e recusado (ws inseguro)", () => {
  erro(construirUrlWebSocket("", "/ws/admin", { producao: false, protocoloPagina: "https:" }), "destino_inseguro");
});

test("configuracao invalida nao usa fallback nem em desenvolvimento", () => {
  for (const ctx of [DEV, PROD]) {
    erro(construirUrlWebSocket("nao e url", "/ws/admin", ctx), "configuracao_invalida");
    erro(construirUrlWebSocket("http://", "/ws/admin", ctx), "configuracao_invalida");
    erro(construirUrlWebSocket("//h.test", "/ws/admin", ctx), "configuracao_invalida");
  }
});

test("valor nao textual e tratado como ausente", () => {
  assert.equal(ok(construirUrlWebSocket(42, "/ws/admin", DEV)), "ws://localhost:8000/ws/admin");
  erro(construirUrlWebSocket({}, "/ws/admin", PROD), "configuracao_ausente");
});

test("protocolos nao suportados", () => {
  for (const v of ["ws://h.test", "wss://h.test", "ftp://h.test", "file:///c:/x", "javascript:alert(1)", "data:text/plain,x", "mailto:a@b.test"]) {
    erro(construirUrlWebSocket(v, "/ws/admin", PROD), "protocolo_nao_suportado");
  }
});

test("credenciais, query e fragmento recusados", () => {
  for (const v of ["https://u:p@h.test", "https://u@h.test", "https://:p@h.test", "https://h.test/?a=1", "https://h.test?", "https://h.test/#x", "https://h.test#"]) {
    erro(construirUrlWebSocket(v, "/ws/admin", PROD), "componentes_nao_permitidos");
  }
});

test("pagina https com destino ws inseguro; pagina http aceita wss", () => {
  erro(construirUrlWebSocket("http://h.test", "/ws/admin", PROD), "destino_inseguro");
  assert.equal(ok(construirUrlWebSocket("https://h.test", "/ws/admin", { producao: false, protocoloPagina: "http:" })), "wss://h.test/ws/admin");
  assert.equal(ok(construirUrlWebSocket("http://h.test", "/ws/admin", { producao: true, protocoloPagina: "http:" })), "ws://h.test/ws/admin");
});

test("endpoint preservado e validado", () => {
  assert.match(ok(construirUrlWebSocket("https://h.test", "/ws/admin", PROD)), /\/ws\/admin$/);
  for (const c of ["ws/admin", "", "/", "/ws/admin/", "/ws/../admin", "/ws/admin?x=1", "/ws admin", undefined]) {
    erro(construirUrlWebSocket("https://h.test", c, PROD), "caminho_invalido");
  }
});

test("mensagens de erro nao contem a configuracao recebida", () => {
  const segredo = "https://usuario:SENHA-SECRETA@h.test/?token=abc";
  const r = construirUrlWebSocket(segredo, "/ws/admin", PROD);
  assert.equal(r.ok, false);
  assert.equal(JSON.stringify(r).includes("SENHA"), false);
  assert.equal(JSON.stringify(r).includes("token"), false);
});

test("URL resultante sem token, query ou fragmento", () => {
  const url = ok(construirUrlWebSocket("https://h.test/api", "/ws/admin", PROD));
  assert.equal(/[?#]/.test(url), false);
  assert.equal(/token/i.test(url), false);
});
