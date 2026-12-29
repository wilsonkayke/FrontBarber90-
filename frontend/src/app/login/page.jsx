"use client";

import { useState, useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import LoginForms from "../../components/Login/LoginForms";
import {
  salvarUltimoMetodo,
  obterUltimoMetodo,
  obterAvisoSessao,
} from "../../utils/authStorage";
import { SessaoObsoletaError, abrirSessao } from "../../lib/sessao";
import { LOGIN_NAO_CONCLUIDO, marcarSessao, mudancaDesde } from "../../lib/tentativaLogin";
import { novaVisita } from "../../lib/visitaGoogle";
import { concluirCadastro, etapaDaUrl, registrarEtapa } from "../../lib/etapasLogin";
import {
  ATRASO_MAXIMO_MS,
  FALHA_TEMPORARIA,
  lerRetryAfter,
  mensagemDeFalha,
  mensagemDeLimite,
} from "../../lib/recuperacaoSenha";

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
  // PC-03: aviso enquanto dura o Retry-After. Só orienta esta tela; quem limita é o backend.
  const [avisoBloqueio, setAvisoBloqueio] = useState("");
  const fimDoBloqueio = useRef(null);
  const timerDoBloqueio = useRef(null);
  const montada = useRef(false);
  const etapaAtual = useRef(null);
  // Quantas vezes o Voltar ou o Avançar do navegador trocou a etapa
  const passagensPeloHistorico = useRef(0);

  // Controle de requisições
  const cadastroEmAndamento = useRef(false);
  const recuperacaoEmAndamento = useRef(false);
  const loginEmAndamento = useRef(false);

  // RC-23: pedido que segue pendente fora da etapa em que começou. Nela, e na tela inicial durante um login, a
  // própria tela já explica a espera.
  const pedidoPendente =
    (cadastrando && etapa !== "cadastro") ||
    (recuperando && etapa !== "recuperar") ||
    (entrando && etapa !== "login" && etapa !== "inicio");

  // Controle do Google
  const googleInicializado = useRef(false);
  const ultimaLarguraGoogle = useRef(0);
  const stateGoogle = useRef(null);
  const cliqueGoogle = useRef(null);

  // Exibição atual da etapa e sessão gravada quando ela começou
  const visitaAtual = useRef(null);
  const marcaDaVisita = useRef(null);

  // Quem decide é o prazo; o timer só atualiza a tela e pode atrasar com a aba suspensa.
  // Reagenda apenas o tempo que falta e nunca envia nada. Devolve se ainda há bloqueio.
  function sincronizarBloqueio() {
    if (fimDoBloqueio.current === null) return false;

    clearTimeout(timerDoBloqueio.current);
    const restante = fimDoBloqueio.current - performance.now();

    if (restante <= 0) {
      fimDoBloqueio.current = null;
      setAvisoBloqueio("");
      return false;
    }

    // 1 ms de folga: a fração de performance.now() não pode virar um minuto a mais
    setAvisoBloqueio(mensagemDeLimite(Math.max(1, Math.ceil((restante - 1) / 1000))));
    timerDoBloqueio.current = setTimeout(
      sincronizarBloqueio,
      Math.min(Math.ceil(restante), ATRASO_MAXIMO_MS),
    );

    return true;
  }

  useEffect(() => {
    montada.current = true;

    // Retomada da aba; visibilitychange chega à janela a partir do documento
    window.addEventListener("focus", sincronizarBloqueio);
    window.addEventListener("visibilitychange", sincronizarBloqueio);

    return () => {
      montada.current = false;
      window.removeEventListener("focus", sincronizarBloqueio);
      window.removeEventListener("visibilitychange", sincronizarBloqueio);
      clearTimeout(timerDoBloqueio.current);
    };
  }, []);

  useEffect(() => {
    etapaAtual.current = etapa;
  }, [etapa]);

  useEffect(() => {
    setUltimoMetodo(obterUltimoMetodo());
    // MO-04: motivo do encerramento, quando a autenticação foi recusada
    setMsgErro(obterAvisoSessao());
  }, []);

  useEffect(() => {
    setEtapa(etapaDaUrl(window.location.search));

    window.addEventListener("popstate", acompanharHistorico);
    return () => window.removeEventListener("popstate", acompanharHistorico);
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

  // Mostra uma etapa sem nada da anterior
  function mostrarEtapa(novaEtapa) {
    setMsgErro("");
    setMsgSucesso("");
    setSenha("");
    setConfirmarSenha("");
    setMostrarSenha(false);
    setMostrarConfirmarSenha(false);

    setEtapa(novaEtapa);

    // O bloqueio continua ao trocar de etapa; na volta, o aviso mostra o tempo que falta
    if (novaEtapa === "recuperar") sincronizarBloqueio();
  }

  // PC-06: Voltar e Avançar do navegador. Quando o aviso chega, a entrada já mudou e não há como recusar: a tela
  // acompanha a URL. Um pedido pendente segue até a resposta, que não vale para a nova visita.
  function acompanharHistorico() {
    // A caminho de outra página: quem cuida é o Next
    if (window.location.pathname !== "/login") return;

    const novaEtapa = etapaDaUrl(window.location.search);
    if (novaEtapa === etapaAtual.current) return;

    etapaAtual.current = novaEtapa;
    passagensPeloHistorico.current += 1;
    mostrarEtapa(novaEtapa);
  }

  // Alterar entre as interfaces
  const alterarEtapa = (novaEtapa) => {
    if (
      loginEmAndamento.current ||
      cadastroEmAndamento.current ||
      recuperacaoEmAndamento.current
    ) {
      return;
    }

    mostrarEtapa(novaEtapa);

    // Atualizar a URL e o histórico sem recarregar a página
    registrarEtapa(window, etapa, novaEtapa);
  };

  // Decide para qual tela mandar o cliente após logar
  const gerenciarRedirecionamentoPosLogin = async (user, sessao, { vigente, mudanca }) => {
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
      // PC-02: consulta presa ao login que a originou
      const response = await sessao.fetch(`${API_URL}/agendamentos/meu-agendamento`, {
        method: "GET",
        cache: "no-store",
      });

      if (!vigente()) return;

      if (response.status === 403) {
        setMsgSucesso("");
        setMsgErro("Você não possui permissão para realizar esta operação.");
        return;
      }

      if (!response.ok) {
        throw new Error(`Erro ao consultar agendamento: ${response.status}`);
      }

      const dados = await response.json();
      if (!vigente()) return;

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
      if (!vigente()) return;

      if (error instanceof SessaoObsoletaError) {
        // Sessão recusada (mostra o aviso dela), encerrada ou trocada em outra aba (trocada: sem aviso)
        setMsgSucesso("");
        setMsgErro(obterAvisoSessao() || (mudanca() === "interrompida" ? LOGIN_NAO_CONCLUIDO : ""));
        return;
      }

      console.error("Erro ao verificar agendamento:", error);

      // Não presumir que o cliente está sem agendamento
      // quando o backend está indisponível.
      alert("Não foi possível verificar seu agendamento. Tente novamente.");
    }
  };

  // Guarda a sessão existente quando a janela do Google foi pedida. O retorno só traz o state, igual para todas
  // as janelas do mesmo botão, e não diz qual delas concluiu: a tentativa vale pela marca do primeiro clique, que
  // um clique posterior nunca substitui. A do último só decide se cabe aviso.
  const registrarCliqueGoogle = (state) => {
    if (state !== stateGoogle.current) return;

    const clique = cliqueGoogle.current;

    if (clique?.state !== state) {
      const marca = marcarSessao();
      cliqueGoogle.current = { state, marca, ultima: marca };
    } else {
      clique.ultima = marcarSessao();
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

      // Sem state seguro não há botão: o retorno dele não poderia ser aceito
      const state = stateGoogle.current;
      if (!state) return;

      // Renderizar com a largura atual
      window.google.accounts.id.renderButton(googleButton, {
        theme: "outline",
        size: "large",
        width: largura,
        shape: "rectangular",
        text: "continue_with",
        logo_alignment: "center",
        state,
        click_listener: () => registrarCliqueGoogle(state),
      });

      ultimaLarguraGoogle.current = largura;
    } catch (error) {
      ultimaLarguraGoogle.current = 0;

      console.error("Erro ao renderizar botão do Google:", error);
    }
  };

  // Troca o state e redesenha o botão: um retorno do botão anterior deixa de ser aceito
  const renovarBotaoGoogle = () => {
    stateGoogle.current = novaVisita();
    ultimaLarguraGoogle.current = 0;
    inicializarEBotarGoogle();
  };

  // RC-23: ao fim de um pedido de outra visita o botão volta com outro state. Uma janela aberta durante a espera
  // não é aproveitada.
  const reativarGoogle = (visita) => {
    if (stateGoogle.current && visitaAtual.current !== visita) renovarBotaoGoogle();
  };

  // Identifica cada visita, mesmo que a etapa se repita. Declarado antes do efeito que desenha o botão.
  useEffect(() => {
    visitaAtual.current = {};
    marcaDaVisita.current = marcarSessao();
    stateGoogle.current = etapa === "inicio" ? novaVisita() : null;
    ultimaLarguraGoogle.current = 0;

    return () => {
      visitaAtual.current = null;
      stateGoogle.current = null;
    };
  }, [etapa]);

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

  const operacaoEmAndamento = () =>
    loginEmAndamento.current ||
    cadastroEmAndamento.current ||
    recuperacaoEmAndamento.current;

  // Antes de enviar: se a sessão já mudou, ou não pôde ser lida, avisa e recusa. Com outra sessão ativa só há
  // aviso se a pessoa clicou de novo depois dela: a origem é ambígua e o botão pareceria quebrado.
  const recusarPorMudanca = (marca, ultima = marca) => {
    const houve = mudancaDesde(marca);
    if (houve === "nenhuma") return false;

    if (visitaAtual.current !== null && (houve !== "outra" || mudancaDesde(ultima) !== "outra")) {
      setMsgErro(LOGIN_NAO_CONCLUIDO);
    }

    return true;
  };

  // Controle comum aos dois logins. A tentativa pertence à visita e à sessão em que começou: fora delas não
  // publica, não navega e não mostra nada.
  const executarLogin = async ({ metodo, erroPadrao, enviar, origem }) => {
    if (operacaoEmAndamento()) return;

    setMsgErro("");
    setMsgSucesso("");

    const visita = visitaAtual.current;
    // No Google, a tentativa começou no clique; no login por senha, agora
    let marca = origem?.marca ?? marcarSessao();

    const vigente = () => visita !== null && visitaAtual.current === visita;
    const mudanca = () => mudancaDesde(marca);
    // Com outra sessão já ativa, o erro desta tentativa não interessa mais. Se ela foi interrompida, é isso
    // que se informa, seja qual for a resposta.
    const mostrarErro = (mensagem) => {
      if (!vigente()) return;

      const houve = mudanca();
      if (houve !== "outra") setMsgErro(houve === "interrompida" ? LOGIN_NAO_CONCLUIDO : mensagem);
    };

    if (recusarPorMudanca(marca, origem?.ultima)) return;

    loginEmAndamento.current = true;
    setEntrando(true);

    try {
      const response = await enviar();
      const data = await response.json();

      if (!vigente()) return;

      if (!response.ok) {
        mostrarErro(tratarMensagemErro(data.detail, erroPadrao));
        return;
      }

      if (!data.access_token || !data.user?.role) {
        mostrarErro("Resposta de autenticação inválida.");
        return;
      }

      if (mudanca() !== "nenhuma") {
        mostrarErro(LOGIN_NAO_CONCLUIDO);
        return;
      }

      const sessao = abrirSessao(data.access_token, data.user);
      marca = { situacao: "ativa", geracao: sessao.geracao };

      salvarUltimoMetodo(metodo);
      setUltimoMetodo(metodo);

      setSenha("");
      setMostrarSenha(false);

      setMsgSucesso("Login realizado com sucesso!");

      await gerenciarRedirecionamentoPosLogin(data.user, sessao, { vigente, mudanca });
    } catch {
      mostrarErro("Erro ao conectar com o servidor.");
    } finally {
      loginEmAndamento.current = false;
      if (montada.current) setEntrando(false);
      reativarGoogle(visita);
    }
  };

  // Retorno sem origem comprovada. O aviso só cabe se não atrapalhar nada em curso.
  const avisarSemOrigem = () => {
    if (
      montada.current &&
      etapaAtual.current === "inicio" &&
      !operacaoEmAndamento() &&
      mudancaDesde(marcaDaVisita.current) !== "outra"
    ) {
      setMsgErro("Não foi possível autenticar com o Google.");
    }
  };

  // CALLBACK GOOGLE
  const handleGoogleLogin = async (response) => {
    const state = response?.state;

    // Sem state não há como saber de que botão veio
    if (state === undefined || state === null || state === "") {
      avisarSemOrigem();
      return;
    }

    // De outra visita ou já usado
    if (state !== stateGoogle.current) return;

    // Uso único: gasto antes de qualquer espera. A tentativa abaixo não depende mais dele.
    const origem = cliqueGoogle.current;
    renovarBotaoGoogle();

    if (operacaoEmAndamento()) return;

    // Sem clique registrado não se sabe qual sessão havia quando a janela foi aberta
    if (origem?.state !== state) {
      avisarSemOrigem();
      return;
    }

    const googleToken = response.credential;

    if (!googleToken) {
      setMsgSucesso("");
      setMsgErro("");

      if (!recusarPorMudanca(origem.marca, origem.ultima)) {
        setMsgErro("Não foi possível autenticar com o Google.");
      }

      return;
    }

    await executarLogin({
      metodo: "google",
      origem,
      erroPadrao: "Erro ao entrar com o Google.",
      enviar: () =>
        fetch(`${API_URL}/auth/google`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            token: googleToken,
          }),
        }),
    });
  };

  // LOGIN NORMAL
  const entrar = () =>
    executarLogin({
      metodo: "email",
      erroPadrao: "E-mail ou senha inválidos.",
      enviar: () =>
        fetch(`${API_URL}/auth/login`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            email,
            senha,
          }),
        }),
    });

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

    // Fora da visita em que começou, a resposta não mexe na tela nem no histórico. Só o cadastro aceito é avisado.
    const visita = visitaAtual.current;
    const marca = marcarSessao();
    const vigente = () => visita !== null && visitaAtual.current === visita;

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

      if (!vigente()) {
        // RC-24: a conta existe. As travas seguraram qualquer outro pedido até aqui, então não há aviso a atropelar.
        // Com outra sessão ativa, ou sem conseguir ler, silêncio.
        if (response.ok && montada.current && ["nenhuma", "interrompida"].includes(mudancaDesde(marca))) {
          setMsgSucesso("Seu cadastro foi concluído. Você já pode entrar com sua conta.");
        }

        return;
      }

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

      // Atualizar a URL após o cadastro. O popstate pode chegar antes da tela nova: a etapa já é o login.
      etapaAtual.current = "login";
      concluirCadastro(window);

      // Preservar o e-mail preenchido
      setMsgErro("");

      setMsgSucesso("Conta criada com sucesso! Entre para continuar.");
    } catch {
      if (vigente()) setMsgErro("Erro ao conectar com o servidor.");
    } finally {
      cadastroEmAndamento.current = false;
      if (montada.current) setCadastrando(false);
      reativarGoogle(visita);
    }
  };

  // RECUPERAÇÃO DE SENHA
  const recuperarSenha = async () => {
    if (
      loginEmAndamento.current ||
      cadastroEmAndamento.current ||
      recuperacaoEmAndamento.current ||
      sincronizarBloqueio()
    ) {
      return;
    }

    // A resposta só mostra mensagem se a recuperação ainda estiver na tela, sem ter saído e voltado pelo histórico
    const visita = visitaAtual.current;
    const passagem = passagensPeloHistorico.current;
    const naTela = () =>
      montada.current && etapaAtual.current === "recuperar" && passagensPeloHistorico.current === passagem;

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

      if (!montada.current) return;

      if (response.status === 429) {
        const segundos = lerRetryAfter(response.headers.get("Retry-After"));

        if (segundos !== null) {
          // Vale mesmo em outra etapa: o aviso só aparece na recuperação
          fimDoBloqueio.current = performance.now() + segundos * 1000;
          sincronizarBloqueio();
        } else if (naTela()) {
          setMsgErro(mensagemDeLimite(null));
        }

        return;
      }

      if (!naTela()) return;

      if (!response.ok) {
        setMsgErro(mensagemDeFalha(response.status));
        return;
      }

      // Mensagem genérica para evitar revelar
      // se existe uma conta cadastrada.
      setMsgSucesso(
        "Se houver uma conta associada a esse e-mail, você receberá as instruções para recuperar sua senha.",
      );
    } catch {
      if (naTela()) setMsgErro(FALHA_TEMPORARIA);
    } finally {
      recuperacaoEmAndamento.current = false;
      if (montada.current) setRecuperando(false);
      reativarGoogle(visita);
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
        msgErro={msgErro || (etapa === "recuperar" ? avisoBloqueio : "")}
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
        recuperacaoBloqueada={Boolean(avisoBloqueio)}
        ultimoMetodo={ultimoMetodo}
        pedidoPendente={pedidoPendente}
      />
    </>
  );
}
