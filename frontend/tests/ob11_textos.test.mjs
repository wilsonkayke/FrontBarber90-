// RF01.4.1 (OB-11): textos dos gráficos do relatório do admin em cada filtro.
// Executa o corpo real do componente até o JSX e avalia ali os textos lidos do próprio JSX, sem React ou navegador.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { nomeServico } from "../src/lib/nomeServico.js";

const codigo = readFileSync(new URL("../src/components/admin/Relatorio.jsx", import.meta.url), "utf8").replaceAll("\r\n", "\n");

// Conteúdo de um elemento: texto fixo ou uma única expressão { ... }.
function conteudo(marca, desde) {
  const abre = codigo.indexOf(`<${marca}`, desde);
  const texto = codigo.slice(codigo.indexOf(">", abre) + 1, codigo.indexOf(`</${marca}>`, abre)).trim().replace(/\s+/g, " ");
  return texto.startsWith("{") ? `(${texto.slice(1, -1)})` : JSON.stringify(texto);
}

function expressaoDaDica(desde) {
  const inicio = codigo.indexOf("formatter={", desde) + "formatter={".length;
  let fim = inicio;
  for (let nivel = 1; nivel > 0; fim++) nivel += { "{": 1, "}": -1 }[codigo[fim]] ?? 0;
  return codigo.slice(inicio, fim - 1);
}

function grafico(dados) {
  const posicao = codigo.indexOf(`data={${dados}}`);
  assert.ok(posicao > 0, `gráfico ${dados} não localizado`);
  const titulo = codigo.lastIndexOf("<h3", posicao);
  return `{ titulo: ${conteudo("h3", titulo)}, descricao: ${conteudo("p", titulo)}, dica: (${expressaoDaDica(posicao)})(3)[0] }`;
}

const corpo = codigo.slice(0, codigo.lastIndexOf("\n  return (")).replace(/^import [\s\S]*?;$/gm, "").replace("export default function", "function");
const tela = new Function("nomeServico", `${corpo}
  return { servicos: ${grafico("dadosGraficoServicos")}, evolucao: ${grafico("dadosGraficoMovimento")},
    barras: dadosGraficoServicos.map((s) => [s.nome, s.quantidade]), linha: dadosGraficoMovimento.map((d) => [d.data, d.atendimentos]),
    totalFinalizados, totalCancelados, destaque: [servicoMaisUtilizado.nome, servicoMaisUtilizado.quantidade] };
}
return Relatorio;`)(nomeServico);

// Um dia com 1 corte e 3 barbas finalizados, e 4 cortes cancelados.
const DIA = { data: "2026-12-14", total_finalizados: 4, total_cancelados: 4, faturamento: 75, servicos: [
  { servico_id: 1, nome: "Corte de cabelo", status: "finalizado", total: 1, valor_total: 30 },
  { servico_id: 1, nome: "Corte de cabelo", status: "cancelado", total: 4, valor_total: 0 },
  { servico_id: 2, nome: "Barba", status: "finalizado", total: 3, valor_total: 45 },
] };
const ver = (filtroStatus) => tela({ dadosRelatorio: [DIA], filtroStatus });

test("MT-25 (OB-11) filtro Cancelados: titulo, descricao e dica falam em cancelamentos", () => {
  const { servicos, evolucao } = ver("cancelados");
  assert.deepEqual(servicos, { titulo: "Cancelamentos por serviço", descricao: "Quantidade de cancelamentos por serviço no período selecionado.", dica: "3 cancelado(s)" });
  assert.deepEqual(evolucao, { titulo: "Evolução dos cancelamentos", descricao: "Acompanhe o volume de cancelamentos ao longo do período.", dica: "3 cancelado(s)" });
});

test("MT-25 (OB-11) demais filtros: textos de atendimentos preservados", () => {
  for (const filtro of ["todos", "finalizados"]) {
    const { servicos, evolucao } = ver(filtro);
    assert.deepEqual(servicos, { titulo: "Atendimentos por serviço", descricao: "Quantidade de serviços realizados no período selecionado.", dica: "3 atendimento(s)" });
    assert.deepEqual(evolucao, { titulo: "Evolução dos atendimentos", descricao: "Acompanhe o volume de atendimentos ao longo do período.", dica: "3 atendimento(s)" });
  }
});

test("MT-25 (OB-11) valores numericos preservados em todos os filtros", () => {
  const numeros = (filtro) => { const { barras, linha, totalFinalizados, totalCancelados, destaque } = ver(filtro); return { barras, linha, totalFinalizados, totalCancelados, destaque }; };
  const finalizados = { barras: [["Corte de cabelo", 1], ["Barba", 3]], linha: [["14/12", 4]], totalFinalizados: 4, totalCancelados: 4, destaque: ["Barba", 3] };
  assert.deepEqual(numeros("todos"), finalizados);
  assert.deepEqual(numeros("finalizados"), finalizados);
  assert.deepEqual(numeros("cancelados"), { ...finalizados, barras: [["Corte de cabelo", 4]] });
});
