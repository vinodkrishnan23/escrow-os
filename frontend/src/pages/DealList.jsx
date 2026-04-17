import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { formatApiDetail } from "../utils/apiDetail.js";

const token = () => localStorage.getItem("access_token");

/** Escrow bank only; missing role treated as allowed (sessions from before role was stored). */
function showDeleteButton() {
  const r = localStorage.getItem("user_role");
  return r === "escrow_bank" || r === null;
}

function userRole() {
  return typeof localStorage !== "undefined" ? localStorage.getItem("user_role") : null;
}

export default function DealList() {
  const [deals, setDeals] = useState([]);
  const [name, setName] = useState("");
  const [delErr, setDelErr] = useState("");
  const [deletingId, setDeletingId] = useState(null);
  const nav = useNavigate();
  const loc = useLocation();

  const load = async () => {
    const r = await fetch("/api/deals", { headers: { Authorization: `Bearer ${token()}` } });
    if (r.ok) setDeals(await r.json());
  };

  useEffect(() => {
    load();
  }, []);

  const create = async (e) => {
    e.preventDefault();
    await fetch("/api/deals", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token()}`,
      },
      body: JSON.stringify({ deal_name: name, description: "" }),
    });
    setName("");
    load();
  };

  const removeDeal = async (dealId, dealName) => {
    setDelErr("");
    const ok = window.confirm(
      `Delete “${dealName}”? This permanently removes the deal and all related data in MongoDB (chunks, sub-accounts, transactions, withdrawal requests, compliance events, chat history, audit log).`,
    );
    if (!ok) return;
    setDeletingId(dealId);
    try {
      const r = await fetch(`/api/deals/${dealId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token()}` },
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setDelErr(formatApiDetail(data.detail) || r.statusText || "Delete failed");
        return;
      }
      if (loc.pathname.includes(dealId)) nav("/deals", { replace: true });
      await load();
    } finally {
      setDeletingId(null);
    }
  };

  const showDelete = showDeleteButton();
  const role = userRole();
  const isEscrow = role === "escrow_bank" || role === null;

  return (
    <div>
      <header className="page-head">
        <h1 className="page-head__title">Deals</h1>
        <p className="card__lead" style={{ marginTop: "0.25rem" }}>
          {isEscrow
            ? "Create a deal shell, then open it to upload the contract PDF."
            : "Deals your role can access. Escrow bank creates the deal and approves extraction; you are added automatically when the deal reaches pending activation or active."}
        </p>
      </header>

      {isEscrow ? (
        <section className="card" style={{ marginBottom: "1.5rem" }}>
          <h2 className="card__title">New deal</h2>
          <form onSubmit={create} style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Deal name"
              required
              className="input-field"
              style={{ flex: "1 1 200px", marginBottom: 0 }}
            />
            <button type="submit" className="btn btn--primary" style={{ alignSelf: "stretch" }}>
              Create
            </button>
          </form>
        </section>
      ) : null}

      {delErr ? <div className="alert alert--error" style={{ marginBottom: "1rem" }}>{delErr}</div> : null}

      {!isEscrow && deals.length === 0 ? (
        <section className="card" style={{ marginBottom: "1.5rem" }}>
          <p style={{ margin: 0, color: "var(--mongo-muted)" }}>
            No deals yet. Escrow bank must <strong>approve extraction</strong> or <strong>Go Live</strong> before this
            role is linked to a deal. Restart the API once to backfill access for deals that were already pending
            activation or active.
          </p>
        </section>
      ) : null}

      <ul className="deal-list">
        {deals.map((d) => (
          <li key={d.deal_id} className="deal-list__item">
            <Link to={`/deals/${d.deal_id}/overview`} className="deal-list__link">
              {d.deal_name}
            </Link>
            <div className="deal-list__actions">
              <span className={d.status === "ACTIVE" ? "badge badge--active" : "badge badge--draft"}>{d.status}</span>
              {showDelete ? (
                <button
                  type="button"
                  className="btn btn--danger"
                  disabled={deletingId === d.deal_id}
                  onClick={() => removeDeal(d.deal_id, d.deal_name)}
                  aria-label={`Delete deal ${d.deal_name}`}
                >
                  {deletingId === d.deal_id ? "…" : "Delete"}
                </button>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
