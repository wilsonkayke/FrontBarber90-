
"use client";

import {
  User,
  Mail,
  Lock,
  Eye,
  EyeOff,
  ArrowLeft,
} from "lucide-react";

export default function CadastroForms({
  email,
  setEmail,
  usuario,
  setUsuario,
  senha,
  setSenha,
  confirmarSenha,
  setConfirmarSenha,
  mostrarSenha,
  setMostrarSenha,
  mostrarConfirmarSenha,
  setMostrarConfirmarSenha,
  cadastrar,
  onVoltar,
  cadastrando = false,
}) {
  const inputClass = `
    w-full bg-slate-900 border border-slate-700
    rounded-xl py-3 pl-10 pr-4 text-white
    placeholder:text-slate-500 outline-none
    focus:border-amber-500 transition-colors
  `;

  return (
    <div className="flex flex-col gap-4 w-full">

      {/* Voltar */}
      <button
        type="button"
        onClick={onVoltar}
        disabled={cadastrando}
        className="flex items-center gap-2 text-slate-400
        hover:text-white text-sm self-start transition-colors"
      >
        <ArrowLeft size={18} />
        Voltar
      </button>

      {/* Título */}
      <div>
        <h2 className="text-2xl font-bold">
          Crie sua conta
        </h2>

        <p className="text-sm text-slate-400 mt-1">
          Cadastre-se e agende seu próximo corte.
        </p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          cadastrar();
        }}
        className="flex flex-col gap-4"
      >

        {/* Nome completo */}
        <div className="flex flex-col gap-2">
          <label
            htmlFor="cadastro-nome"
            className="text-sm font-medium"
          >
            Nome completo
          </label>

          <div className="relative">
            <User
              size={18}
              className="absolute left-3 top-1/2
              -translate-y-1/2 text-slate-400"
            />

            <input
              id="cadastro-nome"
              type="text"
              value={usuario}
              onChange={(e) => setUsuario(e.target.value)}
              placeholder="Seu nome completo"
              autoComplete="name"
              required
              className={inputClass}
            />
          </div>
        </div>

        {/* E-mail */}
        <div className="flex flex-col gap-2">
          <label
            htmlFor="cadastro-email"
            className="text-sm font-medium"
          >
            E-mail
          </label>

          <div className="relative">
            <Mail
              size={18}
              className="absolute left-3 top-1/2
              -translate-y-1/2 text-slate-400"
            />

            <input
              id="cadastro-email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="Seu e-mail"
              autoComplete="email"
              required
              className={inputClass}
            />
          </div>
        </div>

        {/* Senha */}
        <div className="flex flex-col gap-2">
          <label
            htmlFor="cadastro-senha"
            className="text-sm font-medium"
          >
            Senha
          </label>

          <div className="relative">
            <Lock
              size={18}
              className="absolute left-3 top-1/2
              -translate-y-1/2 text-slate-400"
            />

            <input
              id="cadastro-senha"
              type={mostrarSenha ? "text" : "password"}
              value={senha}
              onChange={(e) => setSenha(e.target.value)}
              placeholder="Crie uma senha"
              autoComplete="new-password"
              required
              className={`${inputClass} pr-12`}
            />

            <button
              type="button"
              onClick={() => setMostrarSenha(!mostrarSenha)}
              aria-label={
                mostrarSenha ? "Ocultar senha" : "Mostrar senha"
              }
              className="absolute right-3 top-1/2
              -translate-y-1/2 text-slate-400 hover:text-white"
            >
              {mostrarSenha ? (
                <EyeOff size={20} />
              ) : (
                <Eye size={20} />
              )}
            </button>
          </div>
        </div>

        {/* Confirmar senha */}
        <div className="flex flex-col gap-2">
          <label
            htmlFor="cadastro-confirmar-senha"
            className="text-sm font-medium"
          >
            Confirmar senha
          </label>

          <div className="relative">
            <Lock
              size={18}
              className="absolute left-3 top-1/2
              -translate-y-1/2 text-slate-400"
            />

            <input
              id="cadastro-confirmar-senha"
              type={mostrarConfirmarSenha ? "text" : "password"}
              value={confirmarSenha}
              onChange={(e) => setConfirmarSenha(e.target.value)}
              placeholder="Confirme sua senha"
              autoComplete="new-password"
              required
              className={`${inputClass} pr-12`}
            />

            <button
              type="button"
              onClick={() =>
                setMostrarConfirmarSenha(!mostrarConfirmarSenha)
              }
              aria-label={
                mostrarConfirmarSenha
                  ? "Ocultar confirmação de senha"
                  : "Mostrar confirmação de senha"
              }
              className="absolute right-3 top-1/2
              -translate-y-1/2 text-slate-400 hover:text-white"
            >
              {mostrarConfirmarSenha ? (
                <EyeOff size={20} />
              ) : (
                <Eye size={20} />
              )}
            </button>
          </div>
        </div>

        {/* Criar conta */}
        <button
          type="submit"
          disabled={cadastrando}
          className="w-full bg-amber-500 hover:bg-amber-400
          text-slate-950 font-semibold py-3 rounded-xl
          transition-colors disabled:opacity-50
          disabled:cursor-not-allowed"
        >
          {cadastrando ? "Criando conta..." : "Criar conta"}
        </button>

      </form>

      {/* Retornar ao login */}
      <p className="text-sm text-slate-400 text-center">
        Já possui uma conta?{" "}

        <button
          type="button"
          onClick={onVoltar}
          disabled={cadastrando}
          className="text-amber-400 font-medium hover:underline"
        >
          Entrar
        </button>
      </p>

    </div>
  );
}
