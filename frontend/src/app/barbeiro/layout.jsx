import GuardaSessao from "../../components/AuthContext/GuardaSessao";

export default function BarbeiroAreaLayout({ children }) {
  return <GuardaSessao area="barbeiro">{children}</GuardaSessao>;
}
