"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import FilaForms from "../../components/Fila/FilaForms";
import { SessaoObsoletaError } from "../../lib/sessao";
import { useSessao } from "../../components/AuthContext/GuardaSessao";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export default function FilaPage() {
  const [fila, setFila] = useState(null);
  const [agendamento, setAgendamento] = useState(null);
  const [prazoExpirado, setPrazoExpirado] = useState(false);
  // PC-02: pedidos, WebSocket e navegação presos à sessão que abriu a tela.
  const sessao = useSessao();
  const nomeUser = sessao.usuario?.usuario || "";

  const router = useRouter();

  // Guarda o ID do agendamento mais recente
  const agendamentoIdRef = useRef(null);

  const exit = async () => {
    try {
      console.log("Saindo da fila...");

      const response = await sessao.fetch(`${API_URL}/fila/agendamentos/sair`, {
        method: "DELETE",
      });

      if (!response.ok) {
        console.error("Erro ao sair da fila");
        return;
      }

      router.push("/agenda");
    } catch (error) {
      if (error instanceof SessaoObsoletaError) return;
      console.error("Erro ao sair:", error);
    }
  };

  useEffect(() => {
    let ativo = true;

    async function carregarFila() {
      try {
        const response = await sessao.fetch(`${API_URL}/fila`);

        if (!response.ok) {
          console.error("Erro ao carregar fila:", response.status);
          return;
        }

        const data = await response.json();

        if (ativo) {
          setFila(data);
        }
      } catch (error) {
        if (error instanceof SessaoObsoletaError) return;
        console.error("Erro ao carregar fila:", error);
      }
    }

    async function carregarAgendamento() {
      try {
        const response = await sessao.fetch(
          `${API_URL}/agendamentos/meu-agendamento`,
        );

        if (!response.ok) {
          console.error("Erro ao carregar agendamento:", response.status);
          return;
        }

        const data = await response.json();

        if (ativo) {
          const atual = data.agendamento ?? null;

          setAgendamento(atual);

          if (atual) {
            setPrazoExpirado(false);
          }

          agendamentoIdRef.current = atual?._id
            ? String(atual._id)
            : atual?.id
              ? String(atual.id)
              : null;
        }
      } catch (error) {
        if (error instanceof SessaoObsoletaError) return;
        console.error("Erro ao carregar agendamento:", error);
      }
    }

    async function carregarDados() {
      await Promise.all([carregarFila(), carregarAgendamento()]);
    }

    // Carregamento inicial
    carregarDados();

    // WebSocket

    const wsUrl = API_URL.replace(/^http/, "ws");

    let socket = null;
    let reconnectTimer = null;
    let tentativas = 0;

    // Sessão encerrada ou trocada: fecha a conexão, que não reconecta.
    function sessaoObsoleta() {
      if (sessao.conferir()) return false;

      const anterior = socket;
      socket = null;
      anterior?.close(1000, "Sessão encerrada");

      return true;
    }

    function conectarWebSocket() {
      if (!ativo || sessaoObsoleta()) return;

      // Evita abrir duas conexões simultâneas
      if (
        socket &&
        (socket.readyState === WebSocket.OPEN ||
          socket.readyState === WebSocket.CONNECTING)
      ) {
        return;
      }

      const novaConexao = new WebSocket(`${wsUrl.replace(/\/$/, "")}/ws/fila`);

      socket = novaConexao;

      novaConexao.onopen = () => {
        if (!ativo || socket !== novaConexao || sessaoObsoleta()) return;

        //  console.log("✅ WebSocket aberto");

        novaConexao.send(JSON.stringify({ token: sessao.token }));

        tentativas = 0;

        // Sincroniza os dados após reconectar
        carregarDados();
      };

      novaConexao.onmessage = async (event) => {
        if (!ativo || socket !== novaConexao || sessaoObsoleta()) return;

        try {
          const mensagem = JSON.parse(event.data);
          {/** 
          console.log("Evento WebSocket CLIENTE:", mensagem);
          */}
          // Evento coletivo de atualização da fila
          if (mensagem.tipo === "fila_atualizada") {
            {/** 
            console.log("Atualizando posição na fila...");
            */}
            await carregarFila();

            return;
          }

          // Eventos individuais do agendamento
          const eventosAgendamento = [
            "cliente_chamado",
            "presenca_confirmada",
            "prazo_expirado",
            "atendimento_finalizado",
          ];

          if (!eventosAgendamento.includes(mensagem.tipo)) {
            return;
          }

          const idAtual = agendamentoIdRef.current;

          if (idAtual && String(mensagem.agendamento_id) !== idAtual) {
            return;
          }

          if (mensagem.tipo === "prazo_expirado") {
            console.log(
              "Prazo de comparecimento expirado:",
              mensagem.agendamento_id,
            );

            setPrazoExpirado(true);
          }

          await carregarDados();
        } catch (error) {
          console.warn("Falha ao processar mensagem WebSocket:", error);
        }
      };

      novaConexao.onerror = () => {
        console.warn("⚠️ Falha na conexão WebSocket.");
      };

      novaConexao.onclose = (event) => {
        if (!ativo || socket !== novaConexao) return;

        //  console.warn(`WebSocket fechado. Código: ${event.code}`);

        socket = null;

        // Se estivermos simulando uma desconexão,
        // não iniciar reconexão automática.

        if (event.code === 1008) {
          console.warn("Autenticação WebSocket rejeitada.");
          return;
        }

        if (!sessao.conferir()) return;

        tentativas += 1;

        const atraso = Math.min(1000 * 2 ** (tentativas - 1), 30000);

        reconnectTimer = setTimeout(() => {
          reconnectTimer = null;
          conectarWebSocket();
        }, atraso);
      };
    }

    conectarWebSocket();

    // Polling temporário para recuperação de estado
    //const interval = setInterval(carregarDados, 3000);

    return () => {
      ativo = false;

      if (reconnectTimer !== null) {
        clearTimeout(reconnectTimer);
      }

      if (socket) {
        socket.close(1000, "Página encerrada");
        socket = null;
      }
    };
  }, [sessao]);

  if (!fila) {
    return <p>Carregando...</p>;
  }

  return (
    <FilaForms
      setFila={setFila}
      fila={fila}
      exit={exit}
      sair={() => window.location.replace("/")}
      nomeUser={nomeUser}
      agendamento={agendamento}
      prazoExpirado={prazoExpirado}
      novoAgendamento={() => router.push("/agenda")}
    />
  );
}
