const CHAVE_ULTIMO_METODO = "barberflow_last_login";

// Cada login grava um registro completo e imutável, com geração própria, e só depois troca o ponteiro.
// Trocar o ponteiro é o que efetiva o login. Uma geração é publicada uma única vez.
const PREFIXO_SESSAO = "barberflow_sessao";
const CHAVE_ATUAL = `${PREFIXO_SESSAO}_atual`;
const CHAVE_REGISTRO = `${PREFIXO_SESSAO}:`;
const CHAVE_AVISO = "barberflow_aviso_sessao:";

// Formatos anteriores: nunca são lidos, só removidos depois de um login novo. Quem os tem entra de novo.
const CHAVES_ANTIGAS = ["token", "user", "role", "usuario", `${PREFIXO_SESSAO}_convertida`, `${PREFIXO_SESSAO}_convertida_encerrada`];

// Gerações recusadas pelo backend: não valem mais nesta aba, mesmo que o registro não possa ser removido.
const recusadas = new Set();

export const EVENTO_AUTH = "barberflow:auth-changed";

// Notificar alterações na sessão
export function notificarAlteracaoAuth() {
  window.dispatchEvent(new Event(EVENTO_AUTH));
}

// 128 bits aleatórios: dois logins com o mesmo JWT continuam sendo sessões diferentes.
export function novaGeracao() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

function remover(...chaves) {
  for (const chave of chaves) {
    try {
      localStorage.removeItem(chave);
    } catch {
      // Sobra de uma sessão que já não vale: não impede a operação em curso.
    }
  }
}

// Registro indicado pelo ponteiro, ou null. Lança se o armazenamento estiver indisponível.
export function lerRegistroAtual() {
  const geracao = localStorage.getItem(CHAVE_ATUAL);
  if (geracao === null || recusadas.has(geracao)) return null;

  const texto = localStorage.getItem(CHAVE_REGISTRO + geracao);
  // Outra aba trocou a sessão entre as duas leituras: vale a nova.
  if (texto === null && localStorage.getItem(CHAVE_ATUAL) !== geracao) return lerRegistroAtual();

  try {
    const registro = JSON.parse(texto);
    return registro?.geracao === geracao ? registro : null;
  } catch {
    return null;
  }
}

const LEITURAS_DO_RETRATO = 3;

// O que está gravado agora, para um login em curso perceber se a sessão mudou. Não valida nem autoriza nada.
// "ausente": sem ponteiro. "encerrada": o registro indicado não existe mais. "recusada": pelo backend (401).
// "ilegivel": o registro não pode ser entendido. "indeterminada": o armazenamento não pôde ser lido, ou mudou
// durante todas as leituras.
export function retratoDaSessao() {
  try {
    for (let leitura = 0; leitura < LEITURAS_DO_RETRATO; leitura++) {
      const retrato = lerRetrato();
      if (retrato) return retrato;
    }
  } catch {
    // Tratado abaixo: sem leitura.
  }

  return { situacao: "indeterminada", geracao: null };
}

// Uma leitura completa, ou null se outra aba trocou a sessão no meio dela. Lança se não puder ler.
function lerRetrato() {
  const geracao = localStorage.getItem(CHAVE_ATUAL);
  if (geracao === null) return { situacao: "ausente", geracao };

  const texto = localStorage.getItem(CHAVE_REGISTRO + geracao);
  const recusada = recusadas.has(geracao) || localStorage.getItem(CHAVE_AVISO + geracao) !== null;
  if (localStorage.getItem(CHAVE_ATUAL) !== geracao) return null;

  if (recusada) return { situacao: "recusada", geracao };
  if (texto === null) return { situacao: "encerrada", geracao };

  try {
    const registro = JSON.parse(texto);
    if (registro?.geracao === geracao) return { situacao: "gravada", geracao, registro };
  } catch {
    // Tratado abaixo.
  }

  return { situacao: "ilegivel", geracao };
}

export function geracaoAtual(geracao) {
  try {
    return Boolean(geracao) && lerRegistroAtual()?.geracao === geracao;
  } catch {
    return false;
  }
}

export const geracaoRecusada = (geracao) => recusadas.has(geracao);

// Gravar a sessão do login. Se a gravação falhar, a sessão anterior continua valendo e o erro é repassado.
export function salvarSessao(token, user) {
  const geracao = novaGeracao();
  const registro = { geracao, token, usuario: { ...user, role: user.role.trim().toLowerCase() } };
  let substituida;

  try {
    localStorage.setItem(CHAVE_REGISTRO + geracao, JSON.stringify(registro));
    substituida = localStorage.getItem(CHAVE_ATUAL);
    localStorage.setItem(CHAVE_ATUAL, geracao);
  } catch (erro) {
    remover(CHAVE_REGISTRO + geracao);
    throw erro;
  }

  // Só o que o ponteiro novo já tornou sem efeito. Um registro desconhecido pode ser de um login que
  // outra aba ainda não publicou, e por isso nunca é removido.
  if (substituida !== null) descartarSubstituida(substituida);
  remover(...CHAVES_ANTIGAS);

  notificarAlteracaoAuth();

  return registro;
}

// Remover uma geração que já foi publicada, se o ponteiro indicar outra: ela não volta a valer.
export function descartarSubstituida(geracao) {
  try {
    const atual = localStorage.getItem(CHAVE_ATUAL);
    if (atual === null || atual === geracao) return;
  } catch {
    return;
  }

  remover(CHAVE_REGISTRO + geracao, CHAVE_AVISO + geracao);
}

// Remove só o registro da geração. O resultado descreve o armazenamento deste navegador, não o servidor:
// "encerrada" (era a atual e a remoção foi confirmada), "obsoleta" (já não era a atual) ou "falha"
// (não foi possível remover ou confirmar).
function encerrarRegistro(geracao) {
  const chave = CHAVE_REGISTRO + geracao;
  let eraAtual;

  try {
    eraAtual = localStorage.getItem(CHAVE_ATUAL) === geracao && localStorage.getItem(chave) !== null;
  } catch {
    return "falha";
  }

  try {
    localStorage.removeItem(chave);
    if (localStorage.getItem(chave) === null) return eraAtual ? "encerrada" : "obsoleta";
  } catch {
    // Tratado abaixo: sem confirmação.
  }

  return eraAtual ? "falha" : "obsoleta";
}

// Logout voluntário, sem aviso. Vindo de uma tela obsoleta, não atinge a sessão mais recente.
export function encerrarGeracao(geracao) {
  const resultado = encerrarRegistro(geracao);

  if (resultado !== "falha") notificarAlteracaoAuth();

  return resultado;
}

// MO-04: sessão recusada pelo backend (401). Deixa de valer nesta aba mesmo se a remoção falhar.
export function encerrarSessaoRecusada(geracao) {
  recusadas.add(geracao);

  if (encerrarRegistro(geracao) !== "obsoleta") {
    try {
      localStorage.setItem(CHAVE_AVISO + geracao, "recusada");
    } catch {
      // Sem espaço para gravar: nesta aba, o aviso vem de "recusadas".
    }
  }

  notificarAlteracaoAuth();
}

// Texto do aviso da última sessão deste navegador, se ela foi recusada; caso contrário, vazio
export function obterAvisoSessao() {
  try {
    const ultima = localStorage.getItem(CHAVE_ATUAL);

    return ultima !== null &&
      !geracaoAtual(ultima) &&
      (recusadas.has(ultima) || localStorage.getItem(CHAVE_AVISO + ultima) !== null)
      ? "Sua sessão não é mais válida. Entre novamente."
      : "";
  } catch {
    return "";
  }
}

// Registrar o último método utilizado
export function salvarUltimoMetodo(metodo) {
  if (metodo !== "google" && metodo !== "email") return;

  try {
    localStorage.setItem(CHAVE_ULTIMO_METODO, metodo);
  } catch {
    // É só uma indicação na tela: não desfaz um login já publicado.
  }
}

// Consultar o último método utilizado
export function obterUltimoMetodo() {
  try {
    const metodo = localStorage.getItem(CHAVE_ULTIMO_METODO);

    return metodo === "google" || metodo === "email" ? metodo : null;
  } catch {
    return null;
  }
}
