import { novaGeracao } from "../utils/authStorage.js";

// PC-05: "state" do botão do Google, com 128 bits aleatórios. O SDK o devolve junto da credencial e cada valor
// serve para um único retorno. Sem fonte segura devolve null: não há valor de reserva.
export function novaVisita() {
  try {
    return novaGeracao();
  } catch {
    return null;
  }
}
