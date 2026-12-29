// A-06: conexão WebSocket com reconexão automática (backoff exponencial com jitter).
// Todas as dependências são injetáveis (WebSocket, temporizadores, aleatoriedade e registro),
// o que permite testes determinísticos sem navegador.
//
// Abertura do transporte (onopen) NÃO é autenticação confirmada: o backend não envia ACK.
// A estabilidade de 10 s também não prova autenticação; apenas zera o contador de tentativas.
// Uma mensagem válida do servidor só chega depois da autenticação e também zera o contador.

export const ATRASOS_MS = [1000, 2000, 4000, 8000, 16000, 30000];
export const TETO_MS = 30000;
export const JITTER = 0.2;
export const ESTABILIDADE_MS = 10000;
export const CODIGO_POLITICA = 1008;

// Atraso da tentativa N (N >= 1), com jitter de ±20% e teto absoluto aplicado depois do jitter.
export function calcularAtraso(tentativa, aleatorio = Math.random) {
  const indice = Math.min(Math.max(Math.trunc(Number(tentativa)) || 1, 1), ATRASOS_MS.length) - 1;
  let r = Number(aleatorio());
  if (!Number.isFinite(r) || r < 0) r = 0;
  if (r > 1) r = 1;
  const atraso = Math.round(ATRASOS_MS[indice] * (1 - JITTER + 2 * JITTER * r));
  return Math.min(TETO_MS, Math.max(0, atraso));
}

function exigirFuncao(valor, nome) {
  if (typeof valor !== "function") {
    throw new TypeError(`criarConexaoReconectavel: ${nome} deve ser uma função.`);
  }
}

export function criarConexaoReconectavel({
  url,
  obterToken,
  pertenceASessao = null,
  aoReceber,
  aoReconectar = () => {},
  WebSocketImpl,
  agendar,
  cancelar,
  aleatorio = Math.random,
  registrar = console,
} = {}) {
  if (typeof url !== "string" || !url) {
    throw new TypeError("criarConexaoReconectavel: url inválida.");
  }
  exigirFuncao(obterToken, "obterToken");
  if (pertenceASessao !== null) exigirFuncao(pertenceASessao, "pertenceASessao");
  exigirFuncao(aoReceber, "aoReceber");
  exigirFuncao(aoReconectar, "aoReconectar");
  exigirFuncao(WebSocketImpl, "WebSocketImpl");
  exigirFuncao(agendar, "agendar");
  exigirFuncao(cancelar, "cancelar");

  let ativo = true;
  let socket = null;
  let timerReconexao = null;
  let timerEstabilidade = null;
  let tentativas = 0;
  let aberturas = 0;

  // Mensagens genéricas: nunca incluem token, URL ou detalhes do erro.
  const avisar = (mensagem) => {
    try {
      registrar.warn(mensagem);
    } catch {
      // registro indisponível: ignorado
    }
  };

  // Com pertenceASessao, uma conexão de outra sessão equivale a sessão ausente (PC-02).
  const lerToken = () => {
    try {
      if (pertenceASessao !== null && !pertenceASessao()) return null;
      const token = obterToken();
      return typeof token === "string" && token ? token : null;
    } catch {
      return null;
    }
  };

  // Executa um callback sem deixar exceções síncronas ou Promises rejeitadas sem tratamento.
  const executar = (funcao, ...argumentos) => {
    try {
      const resultado = funcao(...argumentos);
      if (resultado && typeof resultado.then === "function") {
        resultado.then(undefined, () => avisar("Tempo real: falha ao atualizar os dados."));
      }
    } catch {
      avisar("Tempo real: falha ao atualizar os dados.");
    }
  };

  const limparEstabilidade = () => {
    if (timerEstabilidade !== null) {
      cancelar(timerEstabilidade);
      timerEstabilidade = null;
    }
  };

  const desligar = (s) => {
    s.onopen = null;
    s.onmessage = null;
    s.onerror = null;
    s.onclose = null;
    try {
      s.close();
    } catch {
      // socket já encerrado
    }
  };

  function parar() {
    if (!ativo) return;
    ativo = false;
    if (timerReconexao !== null) {
      cancelar(timerReconexao);
      timerReconexao = null;
    }
    limparEstabilidade();
    const atual = socket;
    socket = null;
    if (atual) desligar(atual);
  }

  function encerrar(mensagem) {
    avisar(mensagem);
    parar();
  }

  function agendarReconexao() {
    if (!ativo || timerReconexao !== null || socket !== null) return;
    tentativas += 1;
    const atraso = calcularAtraso(tentativas, aleatorio);
    timerReconexao = agendar(() => {
      timerReconexao = null;
      conectar();
    }, atraso);
  }

  // Falha local de um socket (envio inicial): descarta-o e agenda uma nova tentativa.
  function falhar(s) {
    if (s !== socket) return;
    socket = null;
    limparEstabilidade();
    desligar(s);
    avisar("Tempo real: falha na conexão; nova tentativa agendada.");
    agendarReconexao();
  }

  function conectar() {
    if (!ativo || socket !== null) return;

    if (!lerToken()) {
      encerrar("Tempo real encerrado: sessão ausente.");
      return;
    }

    let s;
    try {
      s = new WebSocketImpl(url);
    } catch {
      avisar("Tempo real: falha ao abrir a conexão; nova tentativa agendada.");
      agendarReconexao();
      return;
    }
    socket = s;
    let abertoEste = false;

    s.onopen = () => {
      if (!ativo || s !== socket || abertoEste) return;
      abertoEste = true;
      // Token lido de novo no momento do envio (logout entre a criação e a abertura).
      const token = lerToken();
      if (!token) {
        encerrar("Tempo real encerrado: sessão ausente.");
        return;
      }
      try {
        s.send(JSON.stringify({ token }));
      } catch {
        falhar(s);
        return;
      }
      aberturas += 1;
      limparEstabilidade();
      timerEstabilidade = agendar(() => {
        timerEstabilidade = null;
        if (ativo && s === socket) tentativas = 0;
      }, ESTABILIDADE_MS);
      if (aberturas > 1) executar(aoReconectar);
    };

    s.onmessage = (evento) => {
      if (!ativo || s !== socket) return;
      if (pertenceASessao !== null && !lerToken()) {
        encerrar("Tempo real encerrado: sessão substituída.");
        return;
      }
      let mensagem;
      try {
        mensagem = JSON.parse(evento.data);
      } catch {
        return;
      }
      if (!mensagem || typeof mensagem !== "object" || Array.isArray(mensagem) || typeof mensagem.tipo !== "string") {
        return;
      }
      tentativas = 0;
      limparEstabilidade();
      executar(aoReceber, mensagem);
    };

    // O erro não agenda: o navegador sempre emite onclose em seguida (evita agendamento duplo).
    s.onerror = () => {
      if (!ativo || s !== socket) return;
      avisar("Tempo real: falha na conexão.");
    };

    s.onclose = (evento) => {
      if (s !== socket) return;
      socket = null;
      limparEstabilidade();
      if (!ativo) return;
      if (evento && evento.code === CODIGO_POLITICA) {
        encerrar("Tempo real encerrado: autenticação rejeitada.");
        return;
      }
      if (pertenceASessao !== null && !lerToken()) {
        encerrar("Tempo real encerrado: sessão substituída.");
        return;
      }
      agendarReconexao();
    };
  }

  conectar();

  return {
    parar,
    estado: () => ({
      ativo,
      conectado: socket !== null,
      tentativas,
      reconexaoPendente: timerReconexao !== null,
      estabilidadePendente: timerEstabilidade !== null,
    }),
  };
}
