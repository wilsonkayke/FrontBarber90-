"use client";

import { useEffect, useState } from "react";
import AgendaRelatorio from "../../../components/Agenda/AgendaRelatorio";
import { SessaoObsoletaError } from "../../../lib/sessao";
import { useSessao } from "../../../components/AuthContext/GuardaSessao";

const API_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export default function RelatorioPage() {
  const sessao = useSessao();
  const [dadosRelatorio, setDadosRelatorio] = useState(null);
  const [loading, setLoading] = useState(true);
  const [erro, setErro] = useState("");
  const nomeUsuario = sessao.usuario?.usuario || "";

  useEffect(() => {
    let ativo = true;

    async function carregarRelatorio() {
      try {
        setLoading(true);
        setErro("");

        const response = await sessao.fetch(
          `${API_URL}/clientes/meu-historico`,
          {
            headers: {
              "Content-Type": "application/json",
            },
            cache: "no-store",
          }
        );

        if (!response.ok) {
          throw new Error("Erro ao carregar relatório.");
        }

        const data = await response.json();

        if (ativo) {
          setDadosRelatorio(data);
        }
      } catch (error) {
        if (error instanceof SessaoObsoletaError) return;
        console.error("Erro ao carregar relatório:", error);

        if (ativo) {
          setErro("Não foi possível carregar o relatório.");
        }
      } finally {
        if (ativo) {
          setLoading(false);
        }
      }
    }

    carregarRelatorio();

    return () => {
      ativo = false;
    };
  }, [sessao]);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <p>Carregando relatório...</p>
      </div>
    );
  }

  if (erro) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <p className="text-red-600">{erro}</p>
      </div>
    );
  }

  return (
    <AgendaRelatorio 
    dados={dadosRelatorio} 
    nomeUsuario={nomeUsuario} 
    />
  )
}