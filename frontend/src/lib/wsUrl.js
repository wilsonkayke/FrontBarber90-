// A-05: construção da URL WebSocket a partir da configuração da API (NEXT_PUBLIC_API_URL).
// Função pura: não lê variáveis de ambiente nem o navegador; recebe tudo por parâmetro.
// Retorna { ok: true, url } ou { ok: false, erro } com um código genérico (sem a URL recebida).

export const API_PADRAO_DESENVOLVIMENTO = "http://localhost:8000";

const PROTOCOLOS = { "http:": "ws:", "https:": "wss:" };
const CAMINHO_VALIDO = /^(\/[A-Za-z0-9_-]+)+$/;

export function construirUrlWebSocket(apiUrl, caminho, { producao, protocoloPagina } = {}) {
  if (typeof caminho !== "string" || !CAMINHO_VALIDO.test(caminho)) {
    return { ok: false, erro: "caminho_invalido" };
  }

  let valor = typeof apiUrl === "string" ? apiUrl.trim() : "";
  if (!valor) {
    // Fallback local exclusivamente fora de produção.
    if (producao !== false) {
      return { ok: false, erro: "configuracao_ausente" };
    }
    valor = API_PADRAO_DESENVOLVIMENTO;
  }

  if (valor.includes("?") || valor.includes("#")) {
    return { ok: false, erro: "componentes_nao_permitidos" };
  }

  let url;
  try {
    url = new URL(valor);
  } catch {
    return { ok: false, erro: "configuracao_invalida" };
  }

  const protocolo = PROTOCOLOS[url.protocol];
  if (!protocolo) {
    return { ok: false, erro: "protocolo_nao_suportado" };
  }
  if (url.username || url.password || url.search || url.hash) {
    return { ok: false, erro: "componentes_nao_permitidos" };
  }
  if (!url.hostname) {
    return { ok: false, erro: "configuracao_invalida" };
  }
  if (protocoloPagina === "https:" && protocolo === "ws:") {
    return { ok: false, erro: "destino_inseguro" };
  }

  const base = url.pathname.replace(/\/+$/, "");
  return { ok: true, url: `${protocolo}//${url.host}${base}${caminho}` };
}
