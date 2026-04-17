import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import DealSubnav from "../components/DealSubnav.jsx";
import { formatApiDetail } from "../utils/apiDetail.js";
import { formatDateTime, formatINR } from "../utils/format.js";

const auth = () => ({ Authorization: `Bearer ${localStorage.getItem("access_token")}` });

function isMaster(a) {
  return Boolean(a.is_master) || a.account_type === "MASTER";
}

function txAccountLabel(t, accountById) {
  const to = t.to_account_id;
  const from = t.from_account_id;
  if (t.transaction_type === "INFLOW" && to) return accountById.get(to)?.account_name || "Master Escrow Account";
  if (t.transaction_type === "WITHDRAWAL" && from) return accountById.get(from)?.account_name || from;
  if (t.transaction_type === "WATERFALL" && to) return accountById.get(to)?.account_name || to;
  if (t.transaction_type === "WATERFALL_RUN") return "Waterfall (summary)";
  if (to) return accountById.get(to)?.account_name || to;
  if (from) return accountById.get(from)?.account_name || from;
  return "—";
}

function txReference(t) {
  if (t.reference != null && String(t.reference)) return String(t.reference);
  if (t.reference_id != null && String(t.reference_id)) return String(t.reference_id);
  if (t.notes) return t.notes.length > 48 ? `${t.notes.slice(0, 48)}…` : t.notes;
  return "—";
}

function previewRowStatus(row) {
  const t = Number(row.transfer_amount) || 0;
  if (t <= 0) return "SKIP";
  if (row.has_shortfall) return "SHORTFALL";
  return "FUNDED";
}

function previewStatusLabel(row) {
  const st = previewRowStatus(row);
  if (st === "FUNDED") return "FUNDED ✓";
  return st;
}

export default function Accounts() {
  const { dealId } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const txSectionRef = useRef(null);
  const role = typeof localStorage !== "undefined" ? localStorage.getItem("user_role") : null;
  const isEscrow = role === "escrow_bank";

  const [deal, setDeal] = useState(null);
  const [accounts, setAccounts] = useState([]);
  const [recentTx, setRecentTx] = useState([]);
  const [loading, setLoading] = useState(true);

  const [successBanner, setSuccessBanner] = useState("");
  const [errorBanner, setErrorBanner] = useState("");

  const [depositOpen, setDepositOpen] = useState(false);
  const [depositAmount, setDepositAmount] = useState("");
  const [depositRef, setDepositRef] = useState("Wire from NHAI — July 2025 tranche");
  const [depositErr, setDepositErr] = useState("");

  const [uiMode, setUiMode] = useState("default");
  const [previewData, setPreviewData] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);

  const [executeConfirmOpen, setExecuteConfirmOpen] = useState(false);
  const [executeBusy, setExecuteBusy] = useState(false);

  const [balanceFlashTick, setBalanceFlashTick] = useState(0);

  const load = useCallback(async () => {
    if (!dealId) return;
    setLoading(true);
    try {
      const [rd, ra, rt] = await Promise.all([
        fetch(`/api/deals/${dealId}`, { headers: auth() }),
        fetch(`/api/deals/${dealId}/accounts`, { headers: auth() }),
        fetch(`/api/deals/${dealId}/accounts/transactions/recent?limit=10`, { headers: auth() }),
      ]);
      if (rd.ok) setDeal(await rd.json());
      if (ra.ok) setAccounts(await ra.json());
      if (rt.ok) setRecentTx(await rt.json());
    } finally {
      setLoading(false);
    }
  }, [dealId]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!location.state?.balanceFlash) return;
    setBalanceFlashTick((x) => x + 1);
    navigate(`${location.pathname}${location.search || ""}`, { replace: true, state: {} });
  }, [location.state, location.pathname, location.search, navigate]);

  const master = accounts.find(isMaster);
  const subs = accounts.filter((a) => !isMaster(a));
  const accountById = new Map(accounts.map((a) => [a.account_id, a]));

  const dealActive = deal?.status === "ACTIVE";
  const controlsDisabled = !dealActive || loading;
  const escrowControlsTitle = !dealActive
    ? deal?.status === "PENDING_ACTIVATION"
      ? "Available after Go Live on Deal overview (complete sub-account setup first)."
      : `Available only when the deal is ACTIVE (currently ${deal?.status || "unknown"}).`
    : undefined;

  const openDeposit = () => {
    setDepositErr("");
    setDepositAmount("");
    setDepositRef("Wire from NHAI — July 2025 tranche");
    setDepositOpen(true);
  };

  const submitDeposit = async () => {
    setDepositErr("");
    const amt = parseFloat(String(depositAmount));
    if (!Number.isFinite(amt) || amt <= 0) {
      setDepositErr("Enter an amount greater than zero.");
      return;
    }
    if (!master?.account_id) {
      setDepositErr("Master account not found.");
      return;
    }
    const r = await fetch(`/api/deals/${dealId}/accounts/${master.account_id}/deposit`, {
      method: "POST",
      headers: { ...auth(), "Content-Type": "application/json" },
      body: JSON.stringify({ amount: amt, reference: depositRef.trim() || "Manual deposit" }),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      setDepositErr(formatApiDetail(j.detail) || "Deposit failed");
      return;
    }
    setDepositOpen(false);
    setSuccessBanner(`✅ ${formatINR(amt)} deposited to master account`);
    await load();
  };

  const runPreview = async () => {
    setPreviewLoading(true);
    setErrorBanner("");
    try {
      const r = await fetch(`/api/deals/${dealId}/waterfall/preview`, {
        method: "POST",
        headers: auth(),
      });
      if (!r.ok) {
        const j = await r.json().catch(() => ({}));
        setErrorBanner(formatApiDetail(j.detail) || "Preview failed");
        return;
      }
      const data = await r.json();
      setPreviewData(data);
      setUiMode("preview");
    } finally {
      setPreviewLoading(false);
    }
  };

  const cancelPreview = () => {
    setUiMode("default");
    setPreviewData(null);
    setExecuteConfirmOpen(false);
  };

  const submitExecute = async () => {
    if (!previewData?.run_id) return;
    setExecuteBusy(true);
    setErrorBanner("");
    try {
      const r = await fetch(`/api/deals/${dealId}/waterfall/execute`, {
        method: "POST",
        headers: { ...auth(), "Content-Type": "application/json" },
        body: JSON.stringify({ run_id: previewData.run_id }),
      });
      if (!r.ok) {
        const j = await r.json().catch(() => ({}));
        setErrorBanner(formatApiDetail(j.detail) || "Execute failed");
        return;
      }
      const data = await r.json();
      const nAccounts = (data.allocations || []).filter((a) => Number(a.transfer_amount) > 0).length;
      setSuccessBanner(
        `✅ Waterfall executed — ${formatINR(data.total_allocated || 0)} distributed across ${nAccounts} accounts`,
      );
      setExecuteConfirmOpen(false);
      setUiMode("default");
      setPreviewData(null);
      setBalanceFlashTick((x) => x + 1);
      await load();
    } finally {
      setExecuteBusy(false);
    }
  };

  const scrollToTx = () => {
    txSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const depositAmtNum = parseFloat(String(depositAmount));
  const depositValid = Number.isFinite(depositAmtNum) && depositAmtNum > 0;

  return (
    <div>
      <Link to="/deals" className="back-link">
        ← All deals
      </Link>
      <DealSubnav dealId={dealId} />
      <header className="page-head">
        <h1 className="page-head__title">Accounts</h1>
        <p className="card__lead" style={{ marginTop: "0.25rem", marginBottom: 0, color: "var(--mongo-muted)" }}>
          Master inflow and priority waterfall distribution.
        </p>
      </header>

      {successBanner ? (
        <div className="alert alert--success accounts-banner" style={{ marginBottom: "1rem" }}>
          {successBanner}
        </div>
      ) : null}
      {errorBanner ? (
        <div className="alert alert--error accounts-banner" style={{ marginBottom: "1rem" }}>
          {errorBanner}
        </div>
      ) : null}

      {isEscrow && deal && !dealActive ? (
        <div className="alert alert--pending accounts-banner" style={{ marginBottom: "1rem" }}>
          {deal.status === "PENDING_ACTIVATION" ? (
            <>
              <strong>Deal is not live yet.</strong> Deposit and waterfall stay disabled until the deal is{" "}
              <strong>ACTIVE</strong>. On{" "}
              <Link to={`/deals/${dealId}/overview`} className="accounts-inline-link">
                Deal overview
              </Link>
              , enter each sub-account&apos;s required balance, click <strong>Save required balances</strong>, then{" "}
              <strong>Go Live</strong>.
            </>
          ) : (
            <>
              <strong>Deal status: {deal.status.replace(/_/g, " ")}.</strong> Deposits and waterfall run only after
              ingestion, extraction approval, and activation. Open{" "}
              <Link to={`/deals/${dealId}/overview`} className="accounts-inline-link">
                Deal overview
              </Link>{" "}
              for the next steps.
            </>
          )}
        </div>
      ) : null}

      <section className="card accounts-master-card">
        <p className="accounts-master-label">Master Escrow Account</p>
        {master ? (
          <>
            <p className="accounts-master-balance">{formatINR(Number(master.current_balance) || 0)}</p>
            {isEscrow ? (
              <div className="accounts-master-actions">
                <button
                  type="button"
                  className="btn btn--outline-escrow"
                  disabled={controlsDisabled}
                  title={escrowControlsTitle}
                  onClick={openDeposit}
                >
                  Deposit Funds
                </button>
                <button
                  type="button"
                  className="btn btn--primary"
                  disabled={controlsDisabled || previewLoading}
                  title={escrowControlsTitle}
                  onClick={runPreview}
                >
                  {previewLoading ? "Loading…" : "Preview Waterfall"}
                </button>
              </div>
            ) : null}
          </>
        ) : (
          <p style={{ margin: 0, color: "var(--mongo-muted)" }}>No master account for this deal.</p>
        )}
      </section>

      {uiMode === "preview" && previewData ? (
        <>
          <div className="wf-flow-arrow" aria-hidden>
            ↓
          </div>
          <section className="card accounts-preview-card">
            <div className="accounts-preview-head">
              <h2 className="accounts-preview-title">Waterfall Preview</h2>
              <p className="accounts-preview-meta">
                Master Balance: {formatINR(previewData.master_balance_before)} →{" "}
                {formatINR(previewData.master_balance_after)} after execution
              </p>
            </div>
            <div className="accounts-preview-table-wrap">
              <table className="accounts-preview-table accounts-preview-table--compact">
                <thead>
                  <tr>
                    <th>Priority</th>
                    <th>Account</th>
                    <th>Transfer</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {(previewData.allocations || []).map((row) => {
                    const st = previewRowStatus(row);
                    return (
                      <tr key={`${row.priority}-${row.account_id}`}>
                        <td>
                          <span className="wf-priority-badge">{row.priority}</span>
                        </td>
                        <td className="accounts-preview-name">{row.account_name}</td>
                        <td>
                          <strong>{formatINR(row.transfer_amount)}</strong>
                        </td>
                        <td>
                          <span className={`wf-status-badge wf-status-badge--${st.toLowerCase()}`}>
                            {previewStatusLabel(row)}
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="accounts-preview-summary">
              <p>
                <strong>Total to be distributed:</strong> {formatINR(previewData.total_allocated)}
              </p>
              <p>
                <strong>Master balance after:</strong> {formatINR(previewData.master_balance_after)}
              </p>
            </div>
            <div className="accounts-preview-footer">
              <button type="button" className="btn btn--ghost" onClick={cancelPreview}>
                Cancel
              </button>
              <button type="button" className="btn btn--primary" onClick={() => setExecuteConfirmOpen(true)}>
                Execute Waterfall
              </button>
            </div>
          </section>
        </>
      ) : (
        <section className="card accounts-sub-grid-wrap">
          <h2 className="accounts-sub-grid-title">Sub-accounts</h2>
          {subs.length === 0 ? (
            <p style={{ margin: 0, color: "var(--mongo-muted)" }}>No sub-accounts yet.</p>
          ) : (
            <div className="accounts-sub-grid">
              {subs.map((a) => {
                const cur = Number(a.current_balance) || 0;
                const req = Number(a.required_balance) || 0;
                const pct = req > 0 ? Math.min(100, (cur / req) * 100) : cur > 0 ? 100 : 0;
                let barClass = "accounts-progress__fill--zero";
                if (req > 0 && cur >= req) barClass = "accounts-progress__fill--ok";
                else if (cur > 0) barClass = "accounts-progress__fill--low";
                return (
                  <article key={a.account_id} className="accounts-sub-card">
                    <h3 className="accounts-sub-card__name">{a.account_name}</h3>
                    <p
                      className="accounts-sub-card__balance"
                      key={`${a.account_id}-${balanceFlashTick}`}
                      data-flash={balanceFlashTick > 0 ? "1" : undefined}
                    >
                      <span className={balanceFlashTick > 0 ? "accounts-balance-flash" : undefined}>
                        {formatINR(cur)}
                      </span>
                    </p>
                    <p className="accounts-sub-card__required">Required: {formatINR(req)}</p>
                    <div className="accounts-progress">
                      <div className={`accounts-progress__fill ${barClass}`} style={{ width: `${pct}%` }} />
                    </div>
                  </article>
                );
              })}
            </div>
          )}
          {balanceFlashTick > 0 ? (
            <p className="accounts-view-tx">
              <button type="button" className="accounts-view-tx-link" onClick={scrollToTx}>
                View Transaction History
              </button>
            </p>
          ) : null}
        </section>
      )}

      <section className="card" id="recent-transactions" ref={txSectionRef}>
        <h2 className="accounts-sub-grid-title">Recent transactions</h2>
        {recentTx.length === 0 ? (
          <p style={{ margin: 0, color: "var(--mongo-muted)" }}>No transactions yet.</p>
        ) : (
          <div className="accounts-tx-table-wrap">
            <table className="accounts-tx-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Type</th>
                  <th>Account</th>
                  <th>Amount</th>
                  <th>Reference</th>
                </tr>
              </thead>
              <tbody>
                {recentTx.map((t) => {
                  const ty = t.transaction_type || "";
                  const badgeClass =
                    ty === "INFLOW"
                      ? "tx-type-badge tx-type-badge--inflow"
                      : ty === "WITHDRAWAL"
                        ? "tx-type-badge tx-type-badge--withdrawal"
                        : ty === "WATERFALL_RUN" || ty === "WATERFALL"
                          ? "tx-type-badge tx-type-badge--waterfall"
                          : "tx-type-badge tx-type-badge--inflow";
                  return (
                    <tr key={t.transaction_id}>
                      <td className="accounts-tx-muted">{t.executed_at ? formatDateTime(t.executed_at) : "—"}</td>
                      <td>
                        <span className={badgeClass}>{ty === "WATERFALL_RUN" ? "WATERFALL" : ty}</span>
                      </td>
                      <td>{txAccountLabel(t, accountById)}</td>
                      <td>{formatINR(Number(t.amount) || 0)}</td>
                      <td className="accounts-tx-ref">{txReference(t)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {depositOpen ? (
        <div className="modal-overlay" role="presentation">
          <div className="modal-panel" role="dialog" aria-modal="true" aria-labelledby="dep-title">
            <h2 id="dep-title" className="modal-panel__title">
              Simulate Fund Inflow
            </h2>
            <p style={{ marginTop: 0, color: "var(--mongo-muted)", fontSize: "0.9rem" }}>
              This simulates a wire transfer arriving into the master account
            </p>
            {depositErr ? <div className="alert alert--error">{depositErr}</div> : null}
            <label className="summary-item__label" htmlFor="dep-amt">
              Amount
            </label>
            <input
              id="dep-amt"
              className="input-field"
              type="number"
              min="0"
              step="1"
              placeholder="Enter amount in ₹"
              value={depositAmount}
              onChange={(e) => setDepositAmount(e.target.value)}
            />
            <p style={{ margin: "0.25rem 0 0.75rem", color: "var(--mongo-muted)", fontSize: "0.82rem" }}>
              Demo: enter ₹1,00,00,000 to fully fund all sub-accounts
            </p>
            <label className="summary-item__label" htmlFor="dep-ref">
              Reference
            </label>
            <input
              id="dep-ref"
              className="input-field"
              placeholder="e.g. Wire from NHAI — July 2025 tranche"
              value={depositRef}
              onChange={(e) => setDepositRef(e.target.value)}
            />
            <div className="modal-panel__actions">
              <button type="button" className="btn btn--ghost" onClick={() => setDepositOpen(false)}>
                Cancel
              </button>
              <button type="button" className="btn btn--primary" disabled={!depositValid} onClick={submitDeposit}>
                Deposit Funds
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {executeConfirmOpen && previewData ? (
        <div className="modal-overlay" role="presentation">
          <div className="modal-panel" role="dialog" aria-modal="true">
            <h2 className="modal-panel__title">Execute Waterfall Distribution</h2>
            <p style={{ color: "var(--mongo-text)", marginTop: 0, fontWeight: 700 }}>
              Distribute {formatINR(previewData.total_allocated)} across{" "}
              {(previewData.allocations || []).filter((a) => Number(a.transfer_amount) > 0).length} accounts?
            </p>
            <p style={{ color: "var(--mongo-muted)", fontSize: "0.88rem", marginTop: "0.35rem" }}>
              This action cannot be undone. One MongoDB transaction credits all sub-accounts and debits the master.
            </p>
            <ul className="accounts-exec-mini">
              {(previewData.allocations || [])
                .filter((a) => Number(a.transfer_amount) > 0)
                .map((a) => (
                  <li key={a.account_id}>
                    <span>{a.account_name}</span>
                    <strong>{formatINR(a.transfer_amount)}</strong>
                  </li>
                ))}
            </ul>
            <div className="modal-panel__actions">
              <button type="button" className="btn btn--ghost" onClick={() => setExecuteConfirmOpen(false)}>
                Cancel
              </button>
              <button type="button" className="btn btn--primary" disabled={executeBusy} onClick={submitExecute}>
                {executeBusy ? "…" : "Execute Now"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
