import GuardaSessao from "../../components/AuthContext/GuardaSessao";

export default function AdminAreaLayout({ children }) {
  return <GuardaSessao area="admin">{children}</GuardaSessao>;
}
