// RF01.2: métricas do painel do barbeiro e do relatório do admin (FAL-0008, FAL-0009, FAL-0011).
// Executa os cálculos reais das telas (o corpo do componente até o JSX), sem React, rede ou navegador.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const ler = (arquivo) => readFileSync(join(SRC, arquivo), "utf8").replaceAll("\r\n", "\n");

// Devolve uma função que executa o componente até o JSX e entrega as variáveis pedidas.
async function calculosDe(arquivo, componente, saidas) {
  let codigo = ler(arquivo);
  const dependencias = {};
  for (const [, lista, origem] of codigo.matchAll(/^import \{([^}]*)\} from "(\.[^"]*\/lib\/[^"]*)";$/gm)) {
    const caminho = resolve(join(SRC, arquivo), "..", origem.endsWith(".js") ? origem : `${origem}.js`);
    const modulo = await import(pathToFileURL(caminho));
    for (const nome of lista.split(",").map((n) => n.trim()).filter(Boolean)) dependencias[nome] = modulo[nome];
  }
  codigo = codigo.replace(/^import [\s\S]*?;$/gm, "").replace("export default function", "function");
  const jsx = codigo.lastIndexOf("\n  return (");
  assert.ok(jsx > 0, `JSX não localizado em ${arquivo}`);
  const nomesEstado = [...codigo.matchAll(/const \[(\w+), \w+\] = useState\(/g)].map((m) => m[1]);
  const fonte = `${codigo.slice(0, jsx)}\n  return { ${saidas.join(", ")} };\n}\nreturn ${componente};`;
  const nomes = ["useState", "useEffect", ...Object.keys(dependencias)];
  return ({ props = {}, estado = {} } = {}) => {
    let i = 0;
    const useState = (inicial) => {
      const nome = nomesEstado[i++];
      return [nome in estado ? estado[nome] : inicial, () => {}];
    };
    return new Function(...nomes, fonte)(useState, () => {}, ...Object.values(dependencias))(props);
  };
}

// Expressão real do cartão, lida do JSX.
function valorDoCartao(titulo, variaveis) {
  const layout = ler("components/barbeiro/LayoutBarber.jsx");
  const inicio = layout.indexOf("value={", layout.indexOf(`title="${titulo}"`)) + "value={".length;
  let fim = inicio;
  for (let nivel = 1; nivel > 0; fim++) nivel += { "{": 1, "}": -1 }[layout[fim]] ?? 0;
  return new Function(...Object.keys(variaveis), `return (${layout.slice(inicio, fim - 1)});`)(...Object.values(variaveis));
}

const telaBarbeiro = await calculosDe("app/barbeiro/page.jsx", "Barbeiro", ["dadosGraficoAtendimentos", "dadosGraficoServicos"]);
const telaAdmin = await calculosDe("components/admin/Relatorio.jsx", "Relatorio",
  ["dadosGraficoServicos", "dadosGraficoMovimento", "servicoMaisUtilizado", "totalFinalizados", "totalCancelados"]);

const barbeiro = (relatorio) => telaBarbeiro({ estado: { dadosAtendimentos: relatorio } });
const cartao = (relatorio) => valorDoCartao("ATENDIMENTOS", { dadosAtendimentos: barbeiro(relatorio).dadosGraficoAtendimentos });
// Lista fixa que a página do admin entrega ao componente.
const FIXOS = ["Corte de cabelo", "Barba", "Corte e barba", "Corte infantil", "Sobrancelha"].map((nome, i) => ({ id: i + 1, nome }));
const admin = (relatorio, filtroStatus = "todos") => telaAdmin({ props: {
  servicos: FIXOS,
  filtroStatus,
  dadosRelatorio: relatorio.filter((d) => filtroStatus === "todos" || d[`total_${filtroStatus}`] > 0),
} });

// Resposta da API: [servico_id, nome, finalizados, cancelados] por dia.
const PRECO = { 1: 30, 2: 15, 3: 45 };
function dia(data, ...servicos) {
  const itens = servicos.flatMap(([servico_id, nome, finalizados, cancelados = 0]) => [
    ...(finalizados ? [{ servico_id, nome, status: "finalizado", total: finalizados, valor_total: finalizados * (PRECO[servico_id] ?? 50) }] : []),
    ...(cancelados ? [{ servico_id, nome, status: "cancelado", total: cancelados, valor_total: 0 }] : []),
  ]);
  const soma = (status) => itens.filter((s) => s.status === status).reduce((t, s) => t + s.total, 0);
  return { data, servicos: itens, total_finalizados: soma("finalizado"), total_cancelados: soma("cancelado"),
    faturamento: itens.reduce((t, s) => t + s.valor_total, 0) };
}
const CORTE = "Corte de cabelo", BARBA = "Barba", CORTE_BARBA = "Corte e barba";
const COMBINADOS = [dia("2026-12-14", [1, CORTE, 1, 4], [2, BARBA, 3])];
const barras = (dados) => Object.fromEntries(dados.map((s) => [s.nome, s.quantidade]));

test("MT-01 sem registros: cartao zero e nenhum destaque", () => {
  assert.equal(cartao([]), 0);
  assert.deepEqual(barbeiro([]).dadosGraficoServicos, []);
  assert.equal(admin([]).servicoMaisUtilizado, null);
});

test("MT-02 um finalizado: cartao mostra 1", () => {
  assert.equal(cartao([dia("2026-12-14", [1, CORTE, 1])]), 1);
});

test("MT-03 varios dias: cartao igual a soma do grafico", () => {
  const relatorio = [dia("2026-12-12", [1, CORTE, 2]), dia("2026-12-13", [2, BARBA, 3]), dia("2026-12-14", [1, CORTE, 1])];
  assert.equal(barbeiro(relatorio).dadosGraficoAtendimentos.reduce((t, d) => t + d.atendimentos, 0), 6);
  assert.equal(cartao(relatorio), 6);
});

test("MT-04 cancelados nao entram no cartao", () => {
  assert.equal(cartao([dia("2026-12-14", [1, CORTE, 2, 3])]), 2);
});

test("MT-05 (parcial, sem navegador) novo finalizado soma 1, e recarga repetida nao conta em dobro", () => {
  const antes = [dia("2026-12-14", [1, CORTE, 2])];
  const depois = [dia("2026-12-14", [1, CORTE, 3])];
  assert.equal(cartao(depois) - cartao(antes), 1);
  assert.equal(cartao(depois), 3);
  assert.equal(cartao(structuredClone(depois)), 3);
});

test("MT-06 (parcial, sem navegador) nova desistencia nao muda o cartao", () => {
  assert.equal(cartao([dia("2026-12-14", [1, CORTE, 2, 1])]), cartao([dia("2026-12-14", [1, CORTE, 2])]));
});

test("MT-07 grafico do barbeiro com nome e quantidade de cada servico", () => {
  const relatorio = [dia("2026-12-13", [1, CORTE, 2], [2, BARBA, 1]), dia("2026-12-14", [1, CORTE, 2], [3, CORTE_BARBA, 2])];
  assert.deepEqual(barras(barbeiro(relatorio).dadosGraficoServicos), { [CORTE]: 4, [BARBA]: 1, [CORTE_BARBA]: 2 });
});

test("MT-08 servico novo do catalogo tem nome nas duas telas", () => {
  const relatorio = [dia("2026-12-14", [6, "Platinado", 1])];
  assert.deepEqual(barras(barbeiro(relatorio).dadosGraficoServicos), { Platinado: 1 });
  assert.deepEqual(barras(admin(relatorio).dadosGraficoServicos), { Platinado: 1 });
});

test("MT-10 servico sem identificacao aparece como tal e nao some do total", () => {
  const relatorio = [dia("2026-12-14", [99, null, 2], [undefined, null, 1])];
  for (const { dadosGraficoServicos } of [barbeiro(relatorio), admin(relatorio)]) {
    assert.equal(dadosGraficoServicos.reduce((t, s) => t + s.quantidade, 0), 3);
    for (const s of dadosGraficoServicos) assert.match(s.nome, /^Serviço não identificado/);
  }
});

test("MT-15 destaque ignora cancelados", () => {
  const { nome, quantidade } = admin(COMBINADOS).servicoMaisUtilizado;
  assert.deepEqual({ nome, quantidade }, { nome: BARBA, quantidade: 3 });
});

test("MT-16 so cancelados: nenhum destaque e total de cancelados preservado", () => {
  const r = admin([dia("2026-12-14", [1, CORTE, 0, 2])]);
  assert.equal(r.servicoMaisUtilizado, null);
  assert.equal(r.totalCancelados, 2);
});

test("MT-17 grafico de servicos segue o filtro de status", () => {
  assert.deepEqual(barras(admin(COMBINADOS, "todos").dadosGraficoServicos), { [CORTE]: 1, [BARBA]: 3 });
  assert.deepEqual(barras(admin(COMBINADOS, "finalizados").dadosGraficoServicos), { [CORTE]: 1, [BARBA]: 3 });
  assert.deepEqual(barras(admin(COMBINADOS, "cancelados").dadosGraficoServicos), { [CORTE]: 4 });
});

test("MT-18 empate no destaque: menor id, em qualquer ordem de chegada", () => {
  const um = [1, CORTE, 2], dois = [2, BARBA, 2];
  assert.equal(admin([dia("2026-12-14", dois, um)]).servicoMaisUtilizado.nome, CORTE);
  assert.equal(admin([dia("2026-12-14", um, dois)]).servicoMaisUtilizado.nome, CORTE);
  const dez = [10, "Hidratação", 2];
  assert.equal(admin([dia("2026-12-14", dez, dois)]).servicoMaisUtilizado.nome, BARBA, "ids numéricos, não texto");
});

test("MT-23 (OB-03) evolucao nao conta cancelados como atendimentos", () => {
  const evolucao = (filtro) => admin(COMBINADOS, filtro).dadosGraficoMovimento.map((d) => d.atendimentos);
  assert.deepEqual(evolucao("todos"), [4]);
  assert.deepEqual(evolucao("finalizados"), [4]);
});

test("MT-24 (OB-03) no filtro Cancelados a evolucao mostra os cancelados e os chama assim", () => {
  const relatorio = [dia("2026-12-14", [1, CORTE, 1, 4], [2, BARBA, 2])];
  assert.deepEqual(admin(relatorio, "cancelados").dadosGraficoMovimento.map((d) => d.atendimentos), [4]);
  const codigo = ler("components/admin/Relatorio.jsx");
  const inicio = codigo.indexOf("formatter={", codigo.indexOf("data={dadosGraficoMovimento}")) + "formatter={".length;
  let fim = inicio;
  for (let nivel = 1; nivel > 0; fim++) nivel += { "{": 1, "}": -1 }[codigo[fim]] ?? 0;
  const dica = (filtroStatus) => new Function("filtroStatus", `return (${codigo.slice(inicio, fim - 1)});`)(filtroStatus)(4)[0];
  assert.equal(dica("cancelados"), "4 cancelado(s)");
  assert.equal(dica("todos"), "4 atendimento(s)");
});
