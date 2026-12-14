"use client";

import {
  createContext,
  useContext,
  useEffect,
  useState,
} from "react";

import {
  EVENTO_AUTH,
  obterUsuarioSessao,
} from "../../utils/authStorage";

const AuthContext = createContext(null);

export default function AuthProvider({ children }) {
  const [usuario, setUsuario] = useState(null);

  useEffect(() => {
    // Sincronizar o estado com o armazenamento
    const sincronizarUsuario = () => {
      setUsuario(obterUsuarioSessao());
    };

    // Alterações realizadas em outras abas
    const sincronizarStorage = (event) => {
      if (
        event.storageArea === window.localStorage &&
        (
          event.key === "token" ||
          event.key === "user" ||
          event.key === null
        )
      ) {
        sincronizarUsuario();
      }
    };

    // Carregar a sessão inicial
    sincronizarUsuario();

    // Alterações na mesma aba
    window.addEventListener(
      EVENTO_AUTH,
      sincronizarUsuario
    );

    // Alterações em outras abas
    window.addEventListener(
      "storage",
      sincronizarStorage
    );

    // Remover listeners ao desmontar
    return () => {
      window.removeEventListener(
        EVENTO_AUTH,
        sincronizarUsuario
      );

      window.removeEventListener(
        "storage",
        sincronizarStorage
      );
    };
  }, []);

  return (
    <AuthContext.Provider value={{ usuario, setUsuario }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}