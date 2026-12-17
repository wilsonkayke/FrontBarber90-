"use client";

import { useEffect, useState } from "react";
import { LayoutBarber } from "../../components/barbeiro/LayoutBarber";
import { construirUrlWebSocket } from "../../lib/wsUrl";
import { criarConexaoReconectavel } from "../../lib/wsReconectavel";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

export default function Barbeiro() {
  // ==============================
  // ESTADOS
  // ==============================
  const [data, setData] = useState([]);
  const [faturamentoHoje, setFaturamentoHoje] = useState(0);
  const [servicos, setServicos] = useState([]);
  const [dadosAtendimentos, setDadosAtendimentos] = useState([]);
  const [dadosServicos, setDadosServicos] = useState([]);
  const [diaSelecionado, setDiaSelecionado] = useState("hoje");
  const [datasDisponiveis, setDatasDisponiveis] = useState([]);
  const [mostrarCalendario, setMostrarCalendario] = useState(false);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState(null);
  const [confirmandoPresenca, setConfirmandoPresenca] = useState(false);
  const [erroPresenca, setErroPresenca] = useState(null);

  // ==============================
  // TOKEN
  // ==============================
  const obterToken = () => {
    if (typeof window === "undefined") {
      return null;
    }
    return localStorage.getItem("token");
  };

  // ==============================
  // HEADERS
  // ==============================
  const getHeaders = () => {
    const token = obterToken();
    return {
      "Content-Type": "application/json",
      ...(token && {
        Authorization: `Bearer ${token}`,
      }),
    };
  };

  const dadosGraficoAtendimentos = dadosAtendimentos.map((item) => ({
    data: item.data
      ? item.data.split("-").reverse().slice(0, 2).join("/")
      : "N/A",

    atendimentos: item.total_finalizados || 0,
  }));

  const dadosGraficoServicos = dadosAtendimentos.reduce((acumulado, dia) => {
    dia.servicos?.forEach((servico) => {
      // Consideramos somente serviços finalizados
      if (servico.status !== "finalizado") return;

      const existente = acumulado.find(
        (item) => item.servico_id === servico.servico_id,
      );

      if (existente) {
        existente.quantidade += servico.total;
      } else {
        acumulado.push({
          servico_id: servico.servico_id,
          quantidade: servico.total,
          nome:
            servicos.find(
              (item) => Number(item.id) === Number(servico.servico_id),
            )?.nome || "Serviço desconhecido",
        });
      }
    });

    return acumulado;
  }, []);

  const DICIONARIO_SERVICOS = [
    { id: 1, nome: "Corte de cabelo", duracao: "15 minutos", preco: 30 },
    { id: 2, nome: "Barba", duracao: "10 minutos", preco: 15 },
    { id: 3, nome: "Corte e barba", duracao: "20 minutos", preco: 45 },
    { id: 4, nome: "Corte infantil", duracao: "20 minutos", preco: 25 },
    { id: 5, nome: "Sobrancelha", duracao: "5 minutos", preco: 5 },
  ];

  // ==============================
  // Gerar datas disponíveis
  // ==============================
  const gerarDatasDisponiveis = (agendamentos) => {
    const agrupamento = {};

    agendamentos.forEach((item) => {
      if (!item.horario) return;

      const data = new Date(item.horario).toLocaleDateString("sv-SE", {
        timeZone: "America/Sao_Paulo",
      });

      if (!agrupamento[data]) {
        agrupamento[data] = 0;
      }
      agrupamento[data]++;
    });

    return Object.entries(agrupamento)
      .map(([data, quantidade]) => ({
        data,
        quantidade,
      }))
      .sort((a, b) => a.data.localeCompare(b.data));
  };

  // ==============================
  // FUNÇÃO GLOBAL DE BUSCA (Ajustada)
  // ==============================
  const buscarAtendimentos = async (isFirstLoad = false) => {
    try {
      if (isFirstLoad) setCarregando(true);

      const response = await fetch(`${API_URL}/barbeiros/barbeiro/dashboard`, {
        headers: getHeaders(),
      });

      const resultado = await response.json();

      if (!response.ok) {
        throw new Error(resultado?.detail || "Erro ao buscar atendimentos.");
      }

      const agendamentos = resultado?.agendamentos || [];
      setData(agendamentos);
      setDatasDisponiveis(gerarDatasDisponiveis(agendamentos));
    } catch (error) {
      console.error("Erro ao buscar atendimentos:", error);
      setErro(error.message);
    } finally {
      setCarregando(false);
    }
  };

  // ==============================
  // RELATÓRIO DE SERVIÇOS
  // ==============================
  const buscarRelatorio = async () => {
    try {
      const response = await fetch(
        `${API_URL}/agendamentos/admin/dashboard/relatorio-atendimentos`,
        {
          headers: getHeaders(),
        },
      );

      if (!response.ok) {
        const erro = await response.text();
        console.log("ERRO AO BUSCAR RELATÓRIO:", erro);
        return;
      }

      const resultado = await response.json();
      setFaturamentoHoje(resultado?.faturamentoHoje || 0);
      setDadosAtendimentos(resultado?.relatorio || []);
    } catch (error) {
      console.error("Erro ao buscar relatório:", error);
    }
  };

  // ==============================
  // CARREGAMENTO INICIAL
  // ==============================
  useEffect(() => {
    buscarAtendimentos(true);
    buscarRelatorio();
  }, []);

  // ==============================
  // WEBSOCKET DO BARBEIRO
  // ==============================
  useEffect(() => {
    // A-05/A-06: URL derivada de NEXT_PUBLIC_API_URL (sem fallback em produção); http -> ws, https -> wss.
    const destino = construirUrlWebSocket(process.env.NEXT_PUBLIC_API_URL, "/ws/barbeiro", {
      producao: process.env.NODE_ENV === "production",
      protocoloPagina: window.location.protocol,
    });

    if (!destino.ok) {
      console.error("WebSocket do barbeiro indisponível: configuração da API ausente ou inválida.");
      return;
    }

    if (!obterToken()) {
      console.error("Token do barbeiro não encontrado.");
      return;
    }

    // A-06: reconexão com backoff (1-30 s, jitter ±20%); para em 1008, sem token ou na limpeza.
    const conexao = criarConexaoReconectavel({
      url: destino.url,
      obterToken,
      aoReceber: async (mensagem) => {
        switch (mensagem.tipo) {
          case "novo_agendamento": 
            await buscarAtendimentos();
            break;

          case "prazo_expirado": 
            await buscarAtendimentos();
            break;

          case "cliente_desistiu": 
            await buscarAtendimentos();
            break;

          case "cliente_chamado": 
            await buscarAtendimentos();
            break;

          case "presenca_confirmada": 
            await buscarAtendimentos();
            break;

          case "atendimento_finalizado": 
            await Promise.all([
              buscarAtendimentos(),
              buscarRelatorio(),
            ]);
            break;

          default:
            console.log("Evento WebSocket não tratado:", mensagem.tipo);
        }
      },
      // Eventos perdidos durante a queda: recarrega as duas fontes, uma independente da outra.
      aoReconectar: () => Promise.allSettled([buscarAtendimentos(), buscarRelatorio()]),
      WebSocketImpl: WebSocket,
      agendar: (funcao, atraso) => setTimeout(funcao, atraso),
      cancelar: (id) => clearTimeout(id),
    });

    return () => {
      conexao.parar();
    };
  }, []);

  // ==============================
  // CHAMAR CLIENTE
  // ==============================
  const handleChamar = async () => {
    try {
      const response = await fetch(`${API_URL}/barbeiros/barbeiro/chamar`, {
        method: "POST",
        headers: getHeaders(),
      });

      const resultado = await response.json();

      if (!response.ok) {
        console.error("Status HTTP:", response.status);
        console.error("Detalhes do erro:", resultado.detail);
        return;
      } 

      await buscarAtendimentos();
    } catch (error) {
      console.error("Falha de comunicação com o backend:", error);
    }
  };

  const handleConfirmarPresenca = async (cliente) => {
    if (confirmandoPresenca) return;

    try {
      setConfirmandoPresenca(true);
      setErroPresenca(null);

      const response = await fetch(
        `${API_URL}/barbeiros/barbeiro/confirmar-presenca`,
        {
          method: "POST",
          headers: getHeaders(),
          body: JSON.stringify({
            agendamento_id: cliente._id,
          }),
        },
      );

      const resultado = await response.json();

      if (!response.ok) {
        setErroPresenca(resultado.detail || "Erro ao confirmar presença.");

        console.warn("Erro ao confirmar presença:", resultado.detail);

        await buscarAtendimentos();
        return;
      } 

      await buscarAtendimentos();
    } catch (error) {
      setErroPresenca("Falha de comunicação com o servidor.");
      console.error("Erro ao confirmar presença:", error);
    } finally {
      setConfirmandoPresenca(false);
    }
  };

  // ==============================
  // FINALIZAR ATENDIMENTO
  // ==============================
  const handleFinalizar = async (cliente) => {
    try {
      const response = await fetch(`${API_URL}/barbeiros/barbeiro/finalizar`, {
        method: "POST",
        headers: getHeaders(),
        body: JSON.stringify({
          agendamento_id: cliente._id,
        }),
      });

      if (!response.ok) {
        const erro = await response.text();
        console.log("ERRO AO FINALIZAR ATENDIMENTO:", erro);
        return;
      }

      await Promise.all([buscarAtendimentos(), buscarRelatorio()]);
    } catch (error) {
      console.error("Erro ao finalizar atendimento:", error);
    }
  };

  // ==============================
  // RENDER
  // ==============================
  return (
    <LayoutBarber
      data={data}
      faturamentoHoje={faturamentoHoje}
      servicos={servicos}
      dicionarioServicos={DICIONARIO_SERVICOS}
      dadosAtendimentos={dadosGraficoAtendimentos}
      dadosServicos={dadosGraficoServicos}
      diaSelecionado={diaSelecionado}
      setDiaSelecionado={setDiaSelecionado}
      datasDisponiveis={datasDisponiveis}
      mostrarCalendario={mostrarCalendario}
      setMostrarCalendario={setMostrarCalendario}
      onChamar={handleChamar}
      onConfirmarPresenca={handleConfirmarPresenca}
      confirmandoPresenca={confirmandoPresenca}
      erroPresenca={erroPresenca}
      onFinalizar={handleFinalizar}
      carregando={carregando}
      erro={erro}
    />
  );
}
