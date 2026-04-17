import { Link, useParams } from "react-router-dom";
import DealSubnav from "../components/DealSubnav.jsx";

export default function Compliance() {
  const { dealId } = useParams();
  return (
    <div>
      <Link to="/deals" className="back-link">
        ← All deals
      </Link>
      <DealSubnav dealId={dealId} />
      <header className="page-head">
        <h1 className="page-head__title">Compliance</h1>
      </header>
      <section className="card">
        <p style={{ margin: 0, color: "var(--mongo-muted)", fontSize: "0.95rem" }}>Dashboard placeholder</p>
      </section>
    </div>
  );
}
