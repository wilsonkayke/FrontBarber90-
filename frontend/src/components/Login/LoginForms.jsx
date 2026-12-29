"use client";

import { Mail, ArrowLeft, Eye, EyeOff, Lock } from "lucide-react";

import CadastroForms from "../Cadastro/CadastroForms";
import RecuperarSenhaForms from "../RecuperarSenha/RecuperarSenhaForms";

export default function LoginForms({
  email,
  senha,
  setEmail,
  setSenha,
  msgErro,
  msgSucesso,
  mostrarSenha,
  setMostrarSenha,
  entrar,
  entrando = false,
  ultimoMetodo,

  etapa,
  setEtapa,
  usuario,
  setUsuario,
  confirmarSenha,
  setConfirmarSenha,
  mostrarConfirmarSenha,
  setMostrarConfirmarSenha,
  cadastrar,
  cadastrando,
  recuperarSenha,
  recuperando,
  recuperacaoBloqueada,
  pedidoPendente = false,
}) {
  return (
    <main className="relative flex flex-col min-h-dvh bg-slate-950 text-white overflow-hidden">
      {/* Imagem de fundo */}
      <div className="absolute inset-x-0 top-0 h-[45dvh]">
        <img
          src="/imagens/principal.jpg"
          alt=""
          className="w-full h-full object-cover select-none"
        />

        {/* Degradê da imagem */}
        <div className="absolute inset-0 bg-linear-to-b from-transparent from-20% via-slate-950/70 via-75% to-slate-950 to-100%" />
      </div>

      {/* Conteúdo principal */}
      <div className="relative z-10 flex flex-1 flex-col justify-end items-center w-full max-w-md mx-auto px-6 pt-[40dvh] pb-8">
        {/* Identidade visual */}
        <div className="flex flex-col items-center text-center mb-8">
          <img
            src="/imagens/BarberFlowRedondo.png"
            alt="Logo BarberFlow"
            className="h-24 w-auto object-contain select-none"
          />

          <h1 className="text-3xl md:text-4xl font-bold tracking-tight mt-3">
            BarberFlow
          </h1>

          <div className="w-16 h-1 bg-amber-500 rounded-full mt-3 mb-4" />

          <p className="text-slate-400 text-sm">
            Seu próximo corte começa aqui.
          </p>
        </div>

        {/* Aviso de desenvolvimento */}
        <div className="w-full bg-slate-800/70 border border-slate-700 rounded-xl p-3 mb-5">
          <p className="text-slate-300 text-xs text-center leading-relaxed">
            ⚠️ Estamos em fase de desenvolvimento!
            <br />
            Cadastro e login podem demorar até 90 segundos. Obrigado pela
            paciência!
          </p>
        </div>

        {/* Mensagem de erro */}
        {msgErro && (
          <div
            role="alert"
            className="w-full bg-red-950/50 text-red-300 border border-red-800 rounded-xl p-3 mb-4 text-sm text-center"
          >
            {msgErro}
          </div>
        )}

        {/* Mensagem de sucesso */}
        {msgSucesso && (
          <div
            role="status"
            className="w-full bg-emerald-950/50 text-emerald-300 border border-emerald-800 rounded-xl p-3 mb-4 text-sm text-center"
          >
            {msgSucesso}
          </div>
        )}
        {/* Pedido iniciado em outra etapa */}
        {pedidoPendente && (
          <div
            role="status"
            className="w-full bg-slate-800/70 text-slate-300 border border-slate-700 rounded-xl p-3 mb-4 text-sm text-center"
          >
            Existe uma solicitação em andamento. Aguarde a conclusão para continuar.
          </div>
        )}
        {/* Opções de autenticação */}
        <div className="w-full max-w-[400px]">
          {/* Tela inicial */}
          <div
            className={etapa === "inicio" ? "flex flex-col gap-3" : "hidden"}
          >
            {/* Google */}
            <div className="relative w-full">
              {ultimoMetodo === "google" && (
                <span
                  className="absolute -top-2 right-2 z-10
        bg-slate-700 text-slate-200 text-[10px]
        font-medium px-2 py-0.5 rounded-md
        border border-slate-600 pointer-events-none"
                >
                  Último utilizado
                </span>
              )}

              <div
                id="googleContainer"
                inert={entrando || pedidoPendente}
                aria-busy={entrando || pedidoPendente}
                className={`flex justify-center w-full min-w-0 ${
                  entrando || pedidoPendente ? "pointer-events-none opacity-50" : ""
                }`}
              >
                <div
                  id="googleButton"
                  className="flex justify-center w-full min-w-0"
                />
              </div>
            </div>

            {/* E-mail */}
            <div className="relative w-full">
              {ultimoMetodo === "email" && (
                <span
                  className="absolute -top-2 right-2 z-10
        bg-slate-700 text-slate-200 text-[10px]
        font-medium px-2 py-0.5 rounded-md
        border border-slate-600 pointer-events-none"
                >
                  Último utilizado
                </span>
              )}

              <button
                type="button"
                onClick={() => setEtapa("login")}
                disabled={entrando}
                className="flex items-center justify-center gap-3
  w-full bg-slate-800 text-white font-medium
  rounded-xl py-2 px-4 border border-slate-700
  transition-colors hover:bg-slate-700
  disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <Mail size={20} />
                Continuar com e-mail
              </button>
            </div>
            {entrando && (
              <p role="status" className="text-sm text-slate-400 text-center">
                Autenticando sua conta...
              </p>
            )}
          </div>

          {/* Formulário de login */}
          {etapa === "login" && (
            <div className="flex flex-col gap-4">
              {/* Voltar */}
              <button
                type="button"
                onClick={() => setEtapa("inicio")}
                disabled={entrando}
                className="flex items-center gap-2 text-slate-400
  hover:text-white text-sm self-start transition-colors
  disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <ArrowLeft size={18} />
                Voltar
              </button>

              {/* Título */}
              <div>
                <h2 className="text-2xl font-bold">Acesse sua conta</h2>

                <p className="text-sm text-slate-400 mt-1">
                  Informe seus dados para continuar.
                </p>
              </div>

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  entrar();
                }}
                className="flex flex-col gap-4"
              >
                {/* E-mail */}
                <div className="flex flex-col gap-2">
                  <label htmlFor="email" className="text-sm font-medium">
                    E-mail
                  </label>

                  <div className="relative">
                    <Mail
                      size={18}
                      className="absolute left-3 top-1/2
              -translate-y-1/2 text-slate-400"
                    />
                    <input
                      id="email"
                      type="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="Seu e-mail"
                      autoComplete="email"
                      required
                      disabled={entrando}
                      className="w-full bg-slate-900 border
  border-slate-700 rounded-xl py-3 pl-10 pr-4
  text-white placeholder:text-slate-500
  outline-none focus:border-amber-500
  transition-colors disabled:opacity-50
  disabled:cursor-not-allowed"
                    />
                  </div>
                </div>

                {/* Senha */}
                <div className="flex flex-col gap-2">
                  <label htmlFor="senha" className="text-sm font-medium">
                    Senha
                  </label>

                  <div className="relative">
                    <Lock
                      size={18}
                      className="absolute left-3 top-1/2
              -translate-y-1/2 text-slate-400"
                    />

                    <input
                      id="senha"
                      type={mostrarSenha ? "text" : "password"}
                      value={senha}
                      onChange={(e) => setSenha(e.target.value)}
                      placeholder="Sua senha"
                      autoComplete="current-password"
                      required
                      disabled={entrando}
                      className="w-full bg-slate-900 border
  border-slate-700 rounded-xl py-3 pl-10 pr-12
  text-white placeholder:text-slate-500
  outline-none focus:border-amber-500
  transition-colors disabled:opacity-50
  disabled:cursor-not-allowed"
                    />

                    <button
                      type="button"
                      onClick={() => setMostrarSenha(!mostrarSenha)}
                      disabled={entrando}
                      aria-label={
                        mostrarSenha ? "Ocultar senha" : "Mostrar senha"
                      }
                      className="absolute right-3 top-1/2
  -translate-y-1/2 text-slate-400 hover:text-white
  disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      {mostrarSenha ? <EyeOff size={20} /> : <Eye size={20} />}
                    </button>
                  </div>
                </div>

                {/* Recuperação de senha */}
                <button
                  type="button"
                  onClick={() => setEtapa("recuperar")}
                  disabled={entrando}
                  className="text-sm text-amber-400 self-end
  hover:text-amber-300 hover:underline
  transition-colors disabled:opacity-50
  disabled:cursor-not-allowed"
                >
                  Esqueci minha senha
                </button>

                {/* Entrar */}
                <button
                  type="submit"
                  disabled={entrando}
                  className="w-full bg-amber-500 hover:bg-amber-400
  text-slate-950 font-semibold py-3 rounded-xl
  transition-colors disabled:opacity-50
  disabled:cursor-not-allowed"
                >
                  {entrando ? "Entrando..." : "Entrar"}
                </button>
              </form>

              {/* Cadastro */}
              <p className="text-sm text-slate-400 text-center">
                Não possui conta?{" "}
                <button
                  type="button"
                  onClick={() => setEtapa("cadastro")}
                  disabled={entrando}
                  className="text-amber-400 font-medium hover:underline
  disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  Cadastre-se
                </button>
              </p>
            </div>
          )}
          {etapa === "cadastro" && (
            <CadastroForms
              email={email}
              setEmail={setEmail}
              usuario={usuario}
              setUsuario={setUsuario}
              senha={senha}
              setSenha={setSenha}
              confirmarSenha={confirmarSenha}
              setConfirmarSenha={setConfirmarSenha}
              mostrarSenha={mostrarSenha}
              setMostrarSenha={setMostrarSenha}
              mostrarConfirmarSenha={mostrarConfirmarSenha}
              setMostrarConfirmarSenha={setMostrarConfirmarSenha}
              cadastrar={cadastrar}
              cadastrando={cadastrando}
              onVoltar={() => setEtapa("login")}
            />
          )}
          {/* Recuperação de senha */}
          {etapa === "recuperar" && (
            <RecuperarSenhaForms
              email={email}
              setEmail={setEmail}
              recuperarSenha={recuperarSenha}
              recuperando={recuperando}
              bloqueado={recuperacaoBloqueada}
              onVoltar={() => setEtapa("login")}
            />
          )}
        </div>

        {/* Política de Privacidade e Termos */}
        <div className="flex flex-wrap items-center justify-center gap-x-5 gap-y-2 mt-6 text-xs text-slate-400">
          <span>Política de Privacidade</span>
          <span>Termos de Uso</span>
        </div>

        {/* Footer */}
        <footer className="mt-8 text-slate-500 text-xs text-center">
          <p>Copyright &copy; 2025-2026 BarberFlow</p>
          <p className="mt-1">Todos os direitos reservados</p>
        </footer>
      </div>
    </main>
  );
}
