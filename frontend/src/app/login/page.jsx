"use client";

import { useState, useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import LoginForms from "../../components/Login/LoginForms";
import {
  limparSessao,
  salvarUltimoMetodo,
  obterUltimoMetodo,
  notificarAlteracaoAuth,
} from "../../utils/authStorage";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export default function LoginPage() {
  const router = useRouter();

  // Estados de login
  const [email, setEmail] = useState("");
  const [senha, setSenha] = useState("");
  const [msgErro, setMsgErro] = useState("");
  const [msgSucesso, setMsgSucesso] = useState("");
  const [mostrarSenha, setMostrarSenha] = useState(false);
  const [entrando, setEntrando] = useState(false);

  // Controle das etapas
  const [etapa, setEtapa] = useState("inicio");
  const [ultimoMetodo, setUltimoMetodo] = useState(null);

  // Estados de cadastro
  const [usuario, setUsuario] = useState("");
  const [confirmarSenha, setConfirmarSenha] = useState("");

  const [mostrarConfirmarSenha, setMostrarConfirmarSenha] = useState(false);

  const [cadastrando, setCadastrando] = useState(false);

  // Estado de recuperação de senha
  const [recuperando, setRecuperando] = useState(false);

  // Controle de requisições
  const cadastroEmAndamento = useRef(false);
  const recuperacaoEmAndamento = useRef(false);
  const loginEmAndamento = useRef(false);

  // Controle do Google
  const googleInicializado = useRef(false);
  const ultimaLarguraGoogle = useRef(0);

  useEffect(() => {
    setUltimoMetodo(obterUltimoMetodo());
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const etapaSolicitada = params.get("etapa");

    if (["cadastro", "login", "recuperar"].includes(etapaSolicitada)) {
      setEtapa(etapaSolicitada);
    }
  }, []);

  // Tratamento das mensagens retornadas pelo backend
  const tratarMensagemErro = (detail, mensagemPadrao) => {
    if (Array.isArray(detail)) {
      const erros = detail
        .map((erro) => erro?.msg)
        .filter((msg) => typeof msg === "string")
        .join(", ");

      return erros || mensagemPadrao;
    }

    return typeof detail === "string" ? detail : mensagemPadrao;
  };

  // Alterar entre as interfaces
  const alterarEtapa = (novaEtapa) => {
    if (
      loginEmAndamento.current ||
      cadastroEmAndamento.current ||
      recuperacaoEmAndamento.current
    ) {
      return;
    }

    setMsgErro("");
    setMsgSucesso("");
    setSenha("");
    setConfirmarSenha("");
    setMostrarSenha(false);
    setMostrarConfirmarSenha(false);

    setEtapa(novaEtapa);

    // Atualizar a URL sem recarregar a página
    const url = new URL(window.location.href);

    if (novaEtapa === "inicio") {
      url.searchParams.delete("etapa");
    } else {
      url.searchParams.set("etapa", novaEtapa);
    }

    window.history.replaceState(null, "", url.toString());
  };

  // Decide para qual tela mandar o cliente após logar
  const gerenciarRedirecionamentoPosLogin = async (user) => {
    const role = user.role?.trim().toLowerCase();

    // 1. Administrador
    if (role === "admin") {
      router.replace("/admin");
      return;
    }

    // 2. Barbeiro
    if (role === "barbeiro") {
      router.replace("/barbeiro");
      return;
    }

    // 3. Cliente
    try {
      const token = localStorage.getItem("token");

      if (!token) {
        router.replace("/login");
        return;
      }

      const response = await fetch(`${API_URL}/agendamentos/meu-agendamento`, {
        method: "GET",
        headers: {
          Authorization: `Bearer ${token}`,
        },
        cache: "no-store",
      });

      if (response.status === 401 || response.status === 403) {
        limparSessao();

        setMsgSucesso("");
        setMsgErro("Não foi possível validar sua sessão. Entre novamente.");

        router.replace("/login");
        return;
      }

      if (!response.ok) {
        throw new Error(`Erro ao consultar agendamento: ${response.status}`);
      }

      const dados = await response.json();
      const agendamento = dados.agendamento;

      if (
        agendamento &&
        [
          "agendado",
          "na_fila",
          "aguardando",
          "chamado",
          "em_atendimento",
        ].includes(agendamento.status)
      ) {
        router.replace("/fila");
        return;
      }

      // Cliente não possui agendamento ativo
      router.replace("/agenda");
    } catch (error) {
      console.error("Erro ao verificar agendamento:", error);

      // Não presumir que o cliente está sem agendamento
      // quando o backend está indisponível.
      alert("Não foi possível verificar seu agendamento. Tente novamente.");
    }
  };

  // Inicializar e renderizar botão Google
  const inicializarEBotarGoogle = () => {
    const googleButton = document.getElementById("googleButton");
    const googleContainer = document.getElementById("googleContainer");

    if (
      !window.google?.accounts?.id ||
      !googleButton ||
      !googleContainer ||
      !process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID ||
      googleContainer.clientWidth === 0
    ) {
      return;
    }

    const largura = Math.min(googleContainer.clientWidth, 400);

    try {
      // Inicializar o SDK apenas uma vez
      if (!googleInicializado.current) {
        window.google.accounts.id.initialize({
          client_id: process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID,
          callback: handleGoogleLogin,
        });

        googleInicializado.current = true;
      }

      // Evitar renderizações desnecessárias
      if (
        ultimaLarguraGoogle.current === largura &&
        googleButton.childElementCount > 0
      ) {
        return;
      }

      // Remover a renderização anterior
      googleButton.replaceChildren();

      // Renderizar com a largura atual
      window.google.accounts.id.renderButton(googleButton, {
        theme: "outline",
        size: "large",
        width: largura,
        shape: "rectangular",
        text: "continue_with",
        logo_alignment: "center",
      });

      ultimaLarguraGoogle.current = largura;
    } catch (error) {
      ultimaLarguraGoogle.current = 0;

      console.error("Erro ao renderizar botão do Google:", error);
    }
  };

  // Inicialização e responsividade do Google
  useEffect(() => {
    if (etapa !== "inicio") return;

    const googleContainer = document.getElementById("googleContainer");

    if (!googleContainer || !process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID) {
      return;
    }

    // Primeira tentativa de renderização
    inicializarEBotarGoogle();

    // Aguardar o carregamento do SDK
    const intervalo = setInterval(() => {
      if (window.google?.accounts?.id) {
        inicializarEBotarGoogle();
        clearInterval(intervalo);
      }
    }, 300);

    // Limitar o tempo de espera pelo SDK
    const limiteEspera = setTimeout(() => {
      clearInterval(intervalo);
    }, 15000);

    // Monitorar alterações na largura do container
    const observer = new ResizeObserver(() => {
      inicializarEBotarGoogle();
    });

    observer.observe(googleContainer);

    // Limpeza ao mudar de etapa ou desmontar
    return () => {
      clearInterval(intervalo);
      clearTimeout(limiteEspera);
      observer.disconnect();
    };
  }, [etapa]);

  // CALLBACK GOOGLE
  const handleGoogleLogin = async (response) => {
    if (
      loginEmAndamento.current ||
      cadastroEmAndamento.current ||
      recuperacaoEmAndamento.current
    ) {
      return;
    }

    setMsgErro("");
    setMsgSucesso("");

    const googleToken = response?.credential;

    if (!googleToken) {
      setMsgErro("Não foi possível autenticar com o Google.");
      return;
    }

    loginEmAndamento.current = true;
    setEntrando(true);

    try {
      const req = await fetch(`${API_URL}/auth/google`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          token: googleToken,
        }),
      });

      const data = await req.json();

      if (!req.ok) {
        setMsgErro(
          tratarMensagemErro(data.detail, "Erro ao entrar com o Google."),
        );

        return;
      }

      if (!data.access_token || !data.user?.role) {
        setMsgErro("Resposta de autenticação inválida.");
        return;
      }

      limparSessao();

      localStorage.setItem("token", data.access_token);
      localStorage.setItem("user", JSON.stringify(data.user));
      localStorage.setItem("role", data.user.role);

      salvarUltimoMetodo("google");
      setUltimoMetodo("google");

      notificarAlteracaoAuth();

      setSenha("");
      setMostrarSenha(false);

      setMsgSucesso("Login realizado com sucesso!");

      await gerenciarRedirecionamentoPosLogin(data.user);
    } catch {
      setMsgErro("Erro ao conectar com o servidor.");
    } finally {
      loginEmAndamento.current = false;
      setEntrando(false);
    }
  };

  // LOGIN NORMAL
  const entrar = async () => {
    if (
      loginEmAndamento.current ||
      cadastroEmAndamento.current ||
      recuperacaoEmAndamento.current
    ) {
      return;
    }

    setMsgErro("");
    setMsgSucesso("");

    loginEmAndamento.current = true;
    setEntrando(true);

    try {
      const response = await fetch(`${API_URL}/auth/login`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          email,
          senha,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        setMsgErro(
          tratarMensagemErro(data.detail, "E-mail ou senha inválidos."),
        );

        return;
      }

      if (!data.access_token || !data.user?.role) {
        setMsgErro("Resposta de autenticação inválida.");
        return;
      }

      limparSessao();

      localStorage.setItem("token", data.access_token);
      localStorage.setItem("user", JSON.stringify(data.user));
      localStorage.setItem("role", data.user.role);

      salvarUltimoMetodo("email");
      setUltimoMetodo("email");

      notificarAlteracaoAuth();

      setSenha("");
      setMostrarSenha(false);

      setMsgSucesso("Login realizado com sucesso!");

      await gerenciarRedirecionamentoPosLogin(data.user);
    } catch {
      setMsgErro("Erro ao conectar com o servidor.");
    } finally {
      loginEmAndamento.current = false;
      setEntrando(false);
    }
  };

  // VALIDAÇÃO DO CADASTRO
  const validarFormularioCadastro = () => {
    const regexEmail = /^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$/;

    if (!regexEmail.test(email.trim())) {
      setMsgErro("E-mail inválido.");
      return false;
    }

    if (usuario.trim().length < 5) {
      setMsgErro("Nome deve ter pelo menos 5 caracteres.");

      return false;
    }

    if (senha.length < 6) {
      setMsgErro("Senha deve ter pelo menos 6 caracteres.");

      return false;
    }

    if (new TextEncoder().encode(senha).length > 72) {
      setMsgErro("Senha muito longa.");
      return false;
    }

    if (senha !== confirmarSenha) {
      setMsgErro("As senhas não conferem.");
      return false;
    }

    return true;
  };

  // CADASTRO
  const cadastrar = async () => {
    // Impede operações simultâneas de autenticação
    if (
      loginEmAndamento.current ||
      cadastroEmAndamento.current ||
      recuperacaoEmAndamento.current
    ) {
      return;
    }

    setMsgErro("");
    setMsgSucesso("");

    if (!validarFormularioCadastro()) return;

    cadastroEmAndamento.current = true;
    setCadastrando(true);

    try {
      const response = await fetch(`${API_URL}/clientes/`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          email: email.trim(),
          usuario: usuario.trim(),
          senha,
          confirmar_senha: confirmarSenha,
        }),
      });

      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        setMsgErro(
          tratarMensagemErro(
            data.detail,
            "Não foi possível realizar o cadastro.",
          ),
        );

        return;
      }

      // Limpar campos do cadastro
      setSenha("");
      setConfirmarSenha("");
      setUsuario("");

      setMostrarSenha(false);
      setMostrarConfirmarSenha(false);

      // Retornar ao login
      setEtapa("login");

      // Atualizar a URL após o cadastro
      const url = new URL(window.location.href);
      url.searchParams.set("etapa", "login");

      window.history.replaceState(null, "", url.toString());

      // Preservar o e-mail preenchido
      setMsgErro("");

      setMsgSucesso("Conta criada com sucesso! Entre para continuar.");
    } catch {
      setMsgErro("Erro ao conectar com o servidor.");
    } finally {
      cadastroEmAndamento.current = false;
      setCadastrando(false);
    }
  };

  // RECUPERAÇÃO DE SENHA
  const recuperarSenha = async () => {
    if (
      loginEmAndamento.current ||
      cadastroEmAndamento.current ||
      recuperacaoEmAndamento.current
    ) {
      return;
    }

    setMsgErro("");
    setMsgSucesso("");

    const emailInformado = email.trim();

    if (!emailInformado) {
      setMsgErro("Informe seu e-mail.");
      return;
    }

    recuperacaoEmAndamento.current = true;
    setRecuperando(true);

    try {
      const response = await fetch(`${API_URL}/auth/forgot-password`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          email: emailInformado,
        }),
      });

      if (!response.ok) {
        setMsgErro("Não foi possível concluir a solicitação. Tente novamente.");
        return;
      }

      // Mensagem genérica para evitar revelar
      // se existe uma conta cadastrada.
      setMsgSucesso(
        "Se houver uma conta associada a esse e-mail, você receberá as instruções para recuperar sua senha.",
      );
    } catch {
      setMsgErro("Erro ao conectar com o servidor.");
    } finally {
      recuperacaoEmAndamento.current = false;
      setRecuperando(false);
    }
  };

  return (
    <>
      <LoginForms
        email={email}
        setEmail={setEmail}
        senha={senha}
        setSenha={setSenha}
        mostrarSenha={mostrarSenha}
        setMostrarSenha={setMostrarSenha}
        msgErro={msgErro}
        msgSucesso={msgSucesso}
        entrar={entrar}
        entrando={entrando}
        etapa={etapa}
        setEtapa={alterarEtapa}
        usuario={usuario}
        setUsuario={setUsuario}
        confirmarSenha={confirmarSenha}
        setConfirmarSenha={setConfirmarSenha}
        mostrarConfirmarSenha={mostrarConfirmarSenha}
        setMostrarConfirmarSenha={setMostrarConfirmarSenha}
        cadastrar={cadastrar}
        cadastrando={cadastrando}
        recuperarSenha={recuperarSenha}
        recuperando={recuperando}
        ultimoMetodo={ultimoMetodo}
      />
    </>
  );
}
