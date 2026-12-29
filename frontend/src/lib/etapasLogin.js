// PC-06: etapas da tela de login no histórico do navegador. Quem diz a etapa é a URL; a entrada guarda só o nome
// da etapa da entrada anterior, e o Next acrescenta os dados internos dele.
const NIVEL = { inicio: 0, login: 1, cadastro: 2, recuperar: 2 };

export function etapaDaUrl(busca) {
  const etapa = new URLSearchParams(busca).get("etapa");
  return Object.hasOwn(NIVEL, etapa) ? etapa : "inicio";
}

// Avançar soma uma entrada. Voltar pela interface usa a entrada anterior, se for a etapa pedida; numa etapa aberta
// direto pelo endereço ela não existe, e a atual é substituída.
export function registrarEtapa({ history, location }, atual, nova) {
  if (nova === atual) return;

  const url = new URL(location.href);

  if (nova === "inicio") {
    url.searchParams.delete("etapa");
  } else {
    url.searchParams.set("etapa", nova);
  }

  // A entrada anterior é a da URL, não a da tela: elas divergem se uma gravação falhou
  try {
    if (NIVEL[nova] > NIVEL[atual]) {
      history.pushState({ etapaAnterior: etapaDaUrl(location.search) }, "", url.toString());
    } else if (history.state?.etapaAnterior === nova) {
      history.back();
    } else {
      history.replaceState(null, "", url.toString());
    }
  } catch {
    // O navegador pode recusar (o Safari limita as gravações por tempo). A etapa muda mesmo assim.
  }
}

// Cadastro concluído: o formulário sai do histórico. Se a entrada anterior já é o login, volta para ela em vez de
// deixar duas iguais; a repetição só aparece no Avançar.
export function concluirCadastro({ history, location }) {
  const url = new URL(location.href);
  url.searchParams.set("etapa", "login");

  try {
    const veioDoLogin = history.state?.etapaAnterior === "login";

    history.replaceState(null, "", url.toString());
    if (veioDoLogin) history.back();
  } catch {
    // A conta já foi criada: a recusa do navegador não pode virar erro de cadastro.
  }
}
