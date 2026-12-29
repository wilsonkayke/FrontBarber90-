// OB-21/RC-19: um login demora, e enquanto isso outra aba pode entrar ou sair. A sessão é marcada no início da
// tentativa e conferida antes de publicar. Entre conferir e gravar não há atomicidade entre abas: a última
// gravação prevalece.
import { retratoDaSessao } from "../utils/authStorage.js";
import { perfilCoerente } from "./sessao.js";

export const LOGIN_NAO_CONCLUIDO = "O login não foi concluído. Tente novamente.";

export function marcarSessao() {
  const { situacao, geracao, registro } = retratoDaSessao();

  if (situacao !== "gravada") return { situacao, geracao };
  return { situacao: perfilCoerente(registro.token, registro.usuario) ? "ativa" : "ilegivel", geracao };
}

// O que houve desde a marca:
// "nenhuma": pode publicar. A recusa por 401 entra aqui: não é logout, e entrar de novo é o esperado.
// "outra": há uma sessão posterior ativa.
// "interrompida": houve logout, ou uma sessão posterior que já terminou.
// "indeterminada": não foi possível ler, agora ou no início.
export function mudancaDesde(marca) {
  const agora = marcarSessao();

  if ([marca.situacao, agora.situacao].includes("indeterminada")) return "indeterminada";
  if (agora.geracao !== marca.geracao) return agora.situacao === "ativa" ? "outra" : "interrompida";

  return agora.situacao === marca.situacao || agora.situacao === "recusada" ? "nenhuma" : "interrompida";
}
