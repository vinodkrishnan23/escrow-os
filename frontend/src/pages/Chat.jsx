import { Link, useParams } from "react-router-dom";
import DealSubnav from "../components/DealSubnav.jsx";
import ChatPanel from "../components/ChatPanel.jsx";

export default function Chat() {
  const { dealId } = useParams();
  return (
    <div>
      <Link to="/deals" className="back-link">
        ← All deals
      </Link>
      <DealSubnav dealId={dealId} />
      <header className="page-head">
        <h1 className="page-head__title">RAG chat</h1>
        <p className="card__lead" style={{ marginTop: "0.25rem", marginBottom: 0 }}>
          Ask questions grounded in the ingested contract chunks.
        </p>
      </header>
      <ChatPanel dealId={dealId} />
    </div>
  );
}
