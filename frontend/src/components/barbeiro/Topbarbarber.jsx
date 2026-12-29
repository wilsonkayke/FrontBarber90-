"use client";

import React, { useEffect, useState } from "react";
import ErroAoSair from "../AuthContext/ErroAoSair";
import { useSessao } from "../AuthContext/GuardaSessao";

export function Topbarbarber() {
  const [userName, setUserName] = useState(null);
  const [isOpen, setIsOpen] = useState(false);
  const sessao = useSessao();
  const [falhaAoSair, setFalhaAoSair] = useState(false);

  // Sem sessão, a guarda encaminha
  const sair = () => setFalhaAoSair(sessao.encerrar() === "falha");

  useEffect(() => {
    const storedName = localStorage.getItem("usuario");

    if (storedName) {
      setUserName(storedName);
    }
  }, []);

  return (
    <header className="fixed top-2 left-2 right-2 md:left-25 md:right-25 z-50 flex items-center gap-4">
      <ErroAoSair visivel={falhaAoSair} />
      <div className="relative flex w-full items-center justify-between rounded-3xl px-6 py-4">
        {/* Fundo */}
        <div
          className="
            absolute
            inset-0
            -z-10
            rounded-3xl
            bg-gray-200/30
            shadow-md
            backdrop-blur-sm
            pointer-events-none
          "
        />

        {/* Logo */}
        <div className="z-10 font-bold text-black">💈 BarberFlow</div>

        {/* Nome do barbeiro */}
        <div className="z-10"></div>

        {/* Lado direito */}
        <div className="z-10 flex items-center gap-4">
          <button
            onClick={sair}
            className="bg-red-500 hover:bg-red-600 px-4 py-2 rounded-xl transition-colors"
          >
            Sair
          </button>
        </div>
      </div>
    </header>
  );
}
