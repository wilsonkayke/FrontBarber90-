"use client";

import { Fragment, createContext, useContext, useEffect, useRef } from "react";
import { usePathname, useRouter } from "next/navigation";
import { decidirGuarda, lerSessao } from "../../lib/sessao";
import { useAuth } from "./AuthContext";

const SessaoContext = createContext(null);

// Sessão da árvore em que o componente está. Uma árvore antiga continua com a dela até ser desmontada.
export function useSessao() {
  const sessao = useContext(SessaoContext);
  if (!sessao) throw new Error("useSessao deve ser usado dentro de GuardaSessao.");
  return sessao;
}

// PC-01: só mostra a área com sessão determinada e perfil compatível.
// A troca de sessão desmonta a interface antiga (conexões, timers e dados) antes de iniciar a nova.
export default function GuardaSessao({ area, children }) {
  const router = useRouter();
  const caminho = usePathname();
  const encaminhando = useRef(false);
  const { sessao, sessaoDaTela } = useAuth();
  const { mostrar, destino } = decidirGuarda(area, sessao);

  useEffect(() => {
    if (destino) {
      // Relido agora: outra sessão pode ter entrado depois desta renderização.
      const destinoAtual = decidirGuarda(area, lerSessao()).destino;
      if (!destinoAtual) return;

      encaminhando.current = true;
      router.replace(destinoAtual);
    } else if (mostrar && encaminhando.current) {
      // Uma sessão válida entrou antes de o encaminhamento anterior terminar: permanece aqui.
      encaminhando.current = false;
      router.replace(caminho);
    }
  }, [area, caminho, destino, mostrar, router]);

  if (!mostrar) return null;

  return (
    <Fragment key={sessao.geracao}>
      <SessaoContext.Provider value={sessaoDaTela}>{children}</SessaoContext.Provider>
    </Fragment>
  );
}
