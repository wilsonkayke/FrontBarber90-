// Aviso da própria tela que tentou sair. Não afirma se a sessão terminou.
export default function ErroAoSair({ visivel }) {
  if (!visivel) return null;

  return (
    <p
      role="alert"
      className="fixed bottom-4 left-1/2 z-50 -translate-x-1/2 rounded-lg bg-red-100 px-4 py-2 text-sm text-red-700 shadow"
    >
      Não foi possível encerrar sua sessão. Tente novamente.
    </p>
  );
}
