"use client";

import { useState } from "react";

import AgendaLayout from "../../components/Agenda/AgendaLayout";
import AgendaTopbar from "../../components/Agenda/AgendaTopbar";
import ErroAoSair from "../../components/AuthContext/ErroAoSair";
import GuardaSessao, { useSessao } from "../../components/AuthContext/GuardaSessao";

export default function Layout({ children }) {
  return (
    <GuardaSessao area="agenda">
      <AgendaInterface>{children}</AgendaInterface>
    </GuardaSessao>
  );
}

function AgendaInterface({ children }) {
  const sessao = useSessao();
  const [falhaAoSair, setFalhaAoSair] = useState(false);
  const nomeUser = sessao.usuario?.usuario || "";

  // Sem sessão, a guarda encaminha
  const sair = () => setFalhaAoSair(sessao.encerrar() === "falha");

  return (
    <AgendaLayout nomeUser={nomeUser} exit={sair}>
      <AgendaTopbar nomeUser={nomeUser} />
      <ErroAoSair visivel={falhaAoSair} />

      {children}
    </AgendaLayout>
  );
}