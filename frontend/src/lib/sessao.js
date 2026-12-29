// PC-01/PC-02: sessão do navegador.
// A fonte de verdade é o registro indicado pelo ponteiro (utils/authStorage.js), aceito só se combinar com o
// próprio JWT. O JWT é lido sem validar a assinatura: isto organiza a interface e não autoriza nada (quem
// autoriza é o backend).
import {
  EVENTO_AUTH,
  descartarSubstituida,
  encerrarGeracao,
  encerrarSessaoRecusada,
  geracaoAtual,
  geracaoRecusada,
  lerRegistroAtual,
  notificarAlteracaoAuth,
  salvarSessao,
} from "../utils/authStorage.js";

const INICIO_DO_PERFIL = { admin: "/admin", barbeiro: "/barbeiro", cliente: "/agenda" };
const PERFIL_DA_AREA = { admin: "admin", barbeiro: "barbeiro", agenda: "cliente", fila: "cliente" };

export const SESSAO_INICIAL = { estado: "determinando", perfil: null, usuario: null, geracao: null };

const normalizar = (perfil) => String(perfil ?? "").trim().toLowerCase();

function decodificarToken(token) {
  try {
    const base64 = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
    const dados = JSON.parse(new TextDecoder().decode(bytes));
    return dados && typeof dados === "object" ? dados : null;
  } catch {
    return null;
  }
}

// Perfil do JWT, ou null se o usuário gravado não for o mesmo do JWT.
export function perfilCoerente(token, usuario) {
  const dados = typeof token === "string" ? decodificarToken(token) : null;
  const perfil = normalizar(dados?.role);

  return Boolean(dados?.id) &&
    Object.hasOwn(INICIO_DO_PERFIL, perfil) &&
    usuario?.id === dados.id &&
    normalizar(usuario.role) === perfil
    ? perfil
    : null;
}

// "ativa" ou "ausente". "indeterminada" indica que o armazenamento não pôde ser lido.
export function lerSessao() {
  try {
    const registro = lerRegistroAtual();
    const { geracao, token, usuario } = registro ?? {};
    const perfil = perfilCoerente(token, usuario);

    return perfil ? { estado: "ativa", geracao, token, usuario, perfil } : { estado: "ausente" };
  } catch {
    return { estado: "ausente", indeterminada: true };
  }
}

// Decide o que uma área protegida mostra e para onde encaminha.
export function decidirGuarda(area, { estado, perfil }) {
  if (estado === "determinando") return { mostrar: false, destino: null };
  if (estado !== "ativa") return { mostrar: false, destino: "/login" };
  if (perfil !== PERFIL_DA_AREA[area]) return { mostrar: false, destino: INICIO_DO_PERFIL[perfil] };
  return { mostrar: true, destino: null };
}

// Acompanha a sessão nesta aba, em outras abas e no retorno à página. A cada mudança entrega o estado da
// interface (sem token) e, à parte, a sessão da mesma leitura, que a guarda fornece à sua árvore.
export function observarSessao({ janela, documento, aoMudar }) {
  let ultimaGeracao = null;
  let publicado = null;

  const conferir = () => {
    const sessao = capturarSessao();

    // Sem leitura não dá para dizer que a sessão mostrada terminou. Os pedidos seguem barrados.
    if (sessao.indeterminada && ultimaGeracao !== null && !geracaoRecusada(ultimaGeracao)) return;

    const { estado, perfil, usuario, geracao } = sessao;
    const interfaceAtual = { estado, perfil, usuario, geracao };
    const texto = JSON.stringify(interfaceAtual);

    if (texto !== publicado) {
      publicado = texto;
      aoMudar(interfaceAtual, sessao);
    }

    // A geração que esta aba mostrava foi publicada; se outro login a substituiu, o registro dela é sobra.
    if (ultimaGeracao !== null && geracao !== ultimaGeracao) descartarSubstituida(ultimaGeracao);
    if (geracao !== null) ultimaGeracao = geracao;
  };

  // Qualquer chave: a leitura é barata e uma aba antiga pode limpar tudo.
  const aoArmazenar = (evento) => {
    if (evento.storageArea === janela.localStorage) conferir();
  };

  conferir();

  janela.addEventListener(EVENTO_AUTH, conferir);
  janela.addEventListener("storage", aoArmazenar);
  // O evento "storage" não chega a páginas congeladas ou restauradas pelo histórico.
  janela.addEventListener("pageshow", conferir);
  documento.addEventListener("visibilitychange", conferir);

  return () => {
    janela.removeEventListener(EVENTO_AUTH, conferir);
    janela.removeEventListener("storage", aoArmazenar);
    janela.removeEventListener("pageshow", conferir);
    documento.removeEventListener("visibilitychange", conferir);
  };
}

// A operação pertencia a uma sessão que terminou ou foi trocada. Quem recebe só libera os próprios recursos:
// não mostra erro, não navega e não atualiza dados. O servidor pode ter concluído o pedido.
export class SessaoObsoletaError extends Error {
  constructor() {
    super("A sessão desta operação não é mais a atual.");
    this.name = "SessaoObsoletaError";
  }
}

// Prende uma tela ou operação à geração da sessão que a originou.
export function criarSessao(registro) {
  const { estado, geracao = null, token = null, usuario = null, perfil = null, indeterminada = false } = registro ?? {};
  const atual = () => geracaoAtual(geracao);

  // Se a sessão já não é a atual, avisa a guarda, que troca a interface.
  const conferir = () => {
    if (atual()) return true;
    notificarAlteracaoAuth();
    return false;
  };

  const exigirAtual = () => {
    if (!conferir()) throw new SessaoObsoletaError();
  };

  const seAtual = async (promessa) => {
    try {
      return await promessa;
    } finally {
      // Também substitui o erro de um pedido obsoleto.
      exigirAtual();
    }
  };

  return {
    estado: estado === "ativa" ? "ativa" : "ausente",
    geracao,
    token,
    usuario,
    perfil,
    indeterminada,
    atual,
    conferir,
    encerrar: () => encerrarGeracao(geracao),
    async fetch(url, opcoes = {}) {
      exigirAtual();

      const resposta = await seAtual(
        fetch(url, {
          ...opcoes,
          headers: { ...opcoes.headers, Authorization: `Bearer ${token}` },
        }).then((recebida) => {
          // A recusa atinge só esta geração, que deixa de ser a atual: seAtual lança em seguida.
          if (recebida.status === 401) encerrarSessaoRecusada(geracao);
          return recebida;
        }),
      );

      return {
        ok: resposta.ok,
        status: resposta.status,
        json: () => seAtual(resposta.json()),
        text: () => seAtual(resposta.text()),
      };
    },
  };
}

// Efetiva um login e devolve a sessão dele.
export function abrirSessao(token, user) {
  const registro = salvarSessao(token, user);
  return criarSessao({ ...registro, estado: "ativa", perfil: registro.usuario.role });
}

// Sessão gravada neste momento, lida pelo observador. As telas recebem a da sua árvore (useSessao).
export const capturarSessao = () => criarSessao(lerSessao());
