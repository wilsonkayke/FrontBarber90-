// PC-03: respostas de POST /auth/forgot-password. O corpo nunca é lido nem exibido.

// Metade do maior inteiro exato: sobra espaço para somar o relógio ao prazo
const PRAZO_MAXIMO_MS = 2 ** 52;

// Segundos inteiros e positivos do Retry-After, como o backend envia; caso contrário, null (prazo desconhecido).
// Uma data HTTP também seria legítima, mas o contrato não a usa e ela dependeria do relógio do computador.
// Prazos que não cabem com exatidão em milissegundos também são desconhecidos.
export function lerRetryAfter(valor) {
  const segundos = /^\d+$/.test(valor ?? "") ? Number(valor) : 0;
  return segundos > 0 && segundos * 1000 <= PRAZO_MAXIMO_MS ? segundos : null;
}

// Maior atraso aceito por setTimeout (cerca de 24 dias)
export const ATRASO_MAXIMO_MS = 2 ** 31 - 1;

export function mensagemDeLimite(segundos) {
  if (segundos === null) return "Muitas solicitações. Tente novamente mais tarde.";

  const minutos = Math.ceil(segundos / 60);
  return `Muitas solicitações. Tente novamente em cerca de ${minutos} ${minutos === 1 ? "minuto" : "minutos"}.`;
}

export const FALHA_TEMPORARIA = "Não foi possível concluir a solicitação no momento. Tente novamente.";

export function mensagemDeFalha(status) {
  if (status === 503) return "Serviço temporariamente indisponível. Tente novamente mais tarde.";
  if (status === 422) return "Confira o e-mail informado.";
  return FALHA_TEMPORARIA;
}
