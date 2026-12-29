"use client";

import { ArrowLeft, Mail } from "lucide-react";

export default function RecuperarSenhaForms({
  email,
  setEmail,
  recuperarSenha,
  recuperando = false,
  bloqueado = false,
  onVoltar,
}) {
  return (
    <div className="flex flex-col gap-4 w-full">

      {/* Voltar */}
      <button
        type="button"
        onClick={onVoltar}
        disabled={recuperando}
        className="flex items-center gap-2 text-sm text-slate-400
        hover:text-white transition-colors self-start
        disabled:opacity-50"
      >
        <ArrowLeft size={18} />
        Voltar
      </button>

      {/* Título */}
      <div className="text-center space-y-2">
        <h2 className="text-2xl font-semibold text-white">
          Recuperar senha
        </h2>

        <p className="text-sm text-slate-400 leading-relaxed">
          Informe o e-mail cadastrado para solicitar
          a recuperação da sua senha.
        </p>
      </div>

      {/* Formulário */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          recuperarSenha();
        }}
        className="flex flex-col gap-4"
      >
        <div className="flex flex-col gap-2">

          <label
            htmlFor="recuperar-email"
            className="text-sm font-medium text-slate-300"
          >
            E-mail
          </label>

          <div className="relative">

            <Mail
              size={18}
              className="absolute left-3 top-1/2
              -translate-y-1/2 text-slate-400"
              aria-hidden="true"
            />

            <input
              id="recuperar-email"
              type="email"
              placeholder="Digite seu e-mail"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="email"
              required
              disabled={recuperando}
              className="w-full rounded-lg border border-slate-700
              bg-slate-900 py-3 pl-10 pr-4 text-white
              placeholder:text-slate-500 outline-none
              focus:border-amber-500 transition-colors
              disabled:opacity-50"
            />

          </div>
        </div>

        {/* Enviar solicitação */}
        <button
          type="submit"
          disabled={recuperando || bloqueado}
          className="w-full rounded-lg bg-amber-500 py-3
          font-semibold text-slate-950 hover:bg-amber-400
          transition-colors disabled:opacity-50
          disabled:cursor-not-allowed"
        >
          {recuperando
            ? "Enviando solicitação..."
            : "Enviar link de recuperação"}
        </button>

      </form>

      {/* Retornar ao login */}
      <p className="text-center text-sm text-slate-400">
        Lembrou sua senha?{" "}
        <button
          type="button"
          onClick={onVoltar}
          disabled={recuperando}
          className="font-medium text-amber-500
          hover:text-amber-400 disabled:opacity-50"
        >
          Entrar
        </button>
      </p>

    </div>
  );
}