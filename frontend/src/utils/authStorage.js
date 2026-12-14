const CHAVE_ULTIMO_METODO = "barberflow_last_login";

export const EVENTO_AUTH = "barberflow:auth-changed";

// Notificar alterações na sessão
export function notificarAlteracaoAuth() {
  window.dispatchEvent(new Event(EVENTO_AUTH));
}

// Limpar os dados da sessão
export function limparSessao() {
  localStorage.removeItem("token");
  localStorage.removeItem("user");
  localStorage.removeItem("role");
  localStorage.removeItem("usuario");

  notificarAlteracaoAuth();
}

// Registrar o último método utilizado
export function salvarUltimoMetodo(metodo) {
  if (metodo === "google" || metodo === "email") {
    localStorage.setItem(CHAVE_ULTIMO_METODO, metodo);
  }
}

// Consultar o último método utilizado
export function obterUltimoMetodo() {
  const metodo = localStorage.getItem(CHAVE_ULTIMO_METODO);

  return metodo === "google" || metodo === "email"
    ? metodo
    : null;
}

// Consultar os dados do usuário da sessão
export function obterUsuarioSessao() {
  try {
    const token = localStorage.getItem("token");
    const usuarioSalvo = localStorage.getItem("user");

    if (!token || !usuarioSalvo) {
      return null;
    }

    const usuario = JSON.parse(usuarioSalvo);

    if (
      !usuario ||
      typeof usuario !== "object" ||
      Array.isArray(usuario)
    ) {
      return null;
    }

    return usuario;
  } catch {
    return null;
  }
}