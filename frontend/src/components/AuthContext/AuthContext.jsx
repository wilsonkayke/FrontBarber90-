"use client";

import {
  createContext,
  useContext,
  useEffect,
  useState,
} from "react";

import { SESSAO_INICIAL, observarSessao } from "../../lib/sessao";

const AuthContext = createContext(null);

export default function AuthProvider({ children }) {
  const [{ sessao, sessaoDaTela }, setAuth] = useState({ sessao: SESSAO_INICIAL, sessaoDaTela: null });

  useEffect(
    () =>
      observarSessao({
        janela: window,
        documento: document,
        // Um só estado: a guarda nunca combina a interface de uma geração com a sessão de outra.
        aoMudar: (sessao, sessaoDaTela) => setAuth({ sessao, sessaoDaTela }),
      }),
    [],
  );

  return (
    <AuthContext.Provider value={{ sessao, sessaoDaTela, usuario: sessao.usuario }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
