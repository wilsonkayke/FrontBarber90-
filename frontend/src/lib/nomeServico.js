// Nome do serviço enviado pela API do relatório. Sem nome (serviço removido do catálogo
// ou registro sem id), o rótulo deixa a ausência explícita.
export function nomeServico({ servico_id, nome }) {
  if (nome) return nome;
  return servico_id == null
    ? "Serviço não identificado"
    : `Serviço não identificado (id ${servico_id})`;
}
