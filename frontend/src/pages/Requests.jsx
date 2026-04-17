import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import DealSubnav from "../components/DealSubnav.jsx";
import { formatApiDetail } from "../utils/apiDetail.js";
import { formatDateTime, formatINR } from "../utils/format.js";

const auth = () => ({ Authorization: `Bearer ${localStorage.getItem("access_token")}` });

const PURPOSE_OPTIONS = [
  { code: "OM_EXPENSE", label: "O&M Expense" },
  { code: "DEBT_SERVICE", label: "Debt Service" },
  { code: "MAINTENANCE", label: "Maintenance" },
  { code: "OTHER", label: "Other" },
];

function purposeLabel(code) {
  return PURPOSE_OPTIONS.find((p) => p.code === code)?.label || code;
}

function dispatchRefresh(dealId) {
  window.dispatchEvent(new CustomEvent("escrow-requests-refresh", { detail: { dealId } }));
}

function statusBadgeClass(status) {
  switch (status) {
    case "SUBMITTED":
      return "req-status req-status--submitted";
    case "UNDER_REVIEW":
      return "req-status req-status--under-review";
    case "APPROVED":
      return "req-status req-status--approved";
    case "REJECTED":
      return "req-status req-status--rejected";
    case "EXECUTED":
      return "req-status req-status--executed";
    default:
      return "req-status req-status--submitted";
  }
}

export default function Requests() {
  const { dealId } = useParams();
  const nav = useNavigate();
  const location = useLocation();
  const focusRequestId = location.state?.focusRequestId;
  const role = typeof localStorage !== "undefined" ? localStorage.getItem("user_role") : null;

  const [dealName, setDealName] = useState("");
  const [accounts, setAccounts] = useState([]);
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState("");
  const [successBanner, setSuccessBanner] = useState("");

  const [showForm, setShowForm] = useState(false);
  const [subAccountId, setSubAccountId] = useState("");
  const [amountStr, setAmountStr] = useState("");
  const [purposeCode, setPurposeCode] = useState("OM_EXPENSE");
  const [purposeDescription, setPurposeDescription] = useState("");
  const [invoiceRef, setInvoiceRef] = useState("");
  const [formApiError, setFormApiError] = useState("");

  const [dialog, setDialog] = useState(null);
  const [approveComment, setApproveComment] = useState("");
  const [rejectComment, setRejectComment] = useState("");
  const [execModalError, setExecModalError] = useState("");

  const loadAll = useCallback(async () => {
    if (!dealId) return;
    setLoading(true);
    setPageError("");
    try {
      const [rd, ra, rr] = await Promise.all([
        fetch(`/api/deals/${dealId}`, { headers: auth() }),
        fetch(`/api/deals/${dealId}/accounts`, { headers: auth() }),
        fetch(`/api/deals/${dealId}/requests`, { headers: auth() }),
      ]);
      if (rd.ok) {
        const d = await rd.json();
        setDealName(d.deal_name || dealId);
      } else setDealName(dealId);
      if (ra.ok) setAccounts(await ra.json());
      else setAccounts([]);
      if (rr.ok) setRequests(await rr.json());
      else setRequests([]);
    } finally {
      setLoading(false);
    }
  }, [dealId]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (!focusRequestId || requests.length === 0) return;
    const t = window.setTimeout(() => {
      document.getElementById(`request-card-${focusRequestId}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }, 200);
    return () => window.clearTimeout(t);
  }, [focusRequestId, requests]);

  const accountById = useMemo(() => {
    const m = new Map();
    for (const a of accounts) m.set(a.account_id, a);
    return m;
  }, [accounts]);

  const selectableAccounts = useMemo(
    () =>
      accounts.filter(
        (a) => !a.is_master && a.account_type !== "MASTER" && a.account_type !== "DISTRIBUTION",
      ),
    [accounts],
  );

  const selectedAccount = subAccountId ? accountById.get(subAccountId) : null;
  const available = selectedAccount ? Number(selectedAccount.current_balance) || 0 : 0;
  const amountNum = parseFloat(String(amountStr));
  const descLen = purposeDescription.trim().length;
  const amtPositive = amountStr !== "" && Number.isFinite(amountNum) && amountNum > 0;
  const amtOk = selectedAccount && amtPositive && amountNum <= available;
  const descOk = descLen >= 10;
  const amountTooHigh = selectedAccount && amountStr !== "" && Number.isFinite(amountNum) && amountNum > available;
  const amountNonPositive = selectedAccount && amountStr !== "" && (!Number.isFinite(amountNum) || amountNum <= 0);

  const resetForm = () => {
    setSubAccountId("");
    setAmountStr("");
    setPurposeCode("OM_EXPENSE");
    setPurposeDescription("");
    setInvoiceRef("");
    setFormApiError("");
  };

  const submitNewRequest = async () => {
    setFormApiError("");
    const desc = purposeDescription.trim();
    if (desc.length < 10 || !subAccountId || !amtOk) return;
    const r = await fetch(`/api/deals/${dealId}/requests`, {
      method: "POST",
      headers: { ...auth(), "Content-Type": "application/json" },
      body: JSON.stringify({
        sub_account_id: subAccountId,
        amount: amountNum,
        purpose_code: purposeCode,
        purpose_description: desc,
        invoice_reference: invoiceRef.trim() || null,
      }),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      setFormApiError(`❌ ${formatApiDetail(j.detail) || "Request failed"}`);
      return;
    }
    setSuccessBanner(
      `✅ Request for ${formatINR(amountNum)} submitted. Awaiting Lenders' Representative approval.`,
    );
    setDialog(null);
    setShowForm(false);
    resetForm();
    await loadAll();
    dispatchRefresh(dealId);
  };

  const submitApprove = async (req) => {
    setPageError("");
    const r = await fetch(`/api/deals/${dealId}/requests/${req.request_id}/approve`, {
      method: "POST",
      headers: { ...auth(), "Content-Type": "application/json" },
      body: JSON.stringify({ comment: approveComment.trim() || null }),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      setPageError(formatApiDetail(j.detail) || "Approve failed");
      return;
    }
    setSuccessBanner("✅ Request approved and forwarded to Escrow Bank.");
    setDialog(null);
    setApproveComment("");
    await loadAll();
    dispatchRefresh(dealId);
  };

  const submitReject = async (req) => {
    setPageError("");
    const c = rejectComment.trim();
    if (!c) return;
    const r = await fetch(`/api/deals/${dealId}/requests/${req.request_id}/reject`, {
      method: "POST",
      headers: { ...auth(), "Content-Type": "application/json" },
      body: JSON.stringify({ comment: c }),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      setPageError(formatApiDetail(j.detail) || "Reject failed");
      return;
    }
    setSuccessBanner("Request rejected.");
    setDialog(null);
    setRejectComment("");
    await loadAll();
    dispatchRefresh(dealId);
  };

  const submitExecute = async (req) => {
    setExecModalError("");
    const r = await fetch(`/api/deals/${dealId}/requests/${req.request_id}/execute`, {
      method: "POST",
      headers: auth(),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      const msg = formatApiDetail(j.detail) || "Execution failed";
      setExecModalError(msg.startsWith("❌") ? msg : `❌ ${msg}`);
      return;
    }
    const data = await r.json().catch(() => ({}));
    const amt = Number(data.amount ?? req.amount);
    setSuccessBanner(`✅ Payment of ${formatINR(amt)} executed successfully`);
    setDialog(null);
    setExecModalError("");
    await loadAll();
    dispatchRefresh(dealId);
    window.setTimeout(() => nav(`/deals/${dealId}/accounts`, { state: { balanceFlash: true } }), 2000);
  };

  const openConfirmNew = () => {
    setFormApiError("");
    if (!subAccountId || !amtOk || !descOk) return;
    setDialog({ kind: "confirmNew" });
  };

  const concList = role === "concessionaire" ? requests : [];
  const submittedCount = concList.filter((x) => x.status === "SUBMITTED").length;
  const lendersList = role === "lenders_rep" ? requests : [];
  const escrowList = role === "escrow_bank" ? requests : [];
  const authorityList = role === "authority" ? requests : [];

  const formValid =
    subAccountId && amtOk && descOk && purposeCode && !amountTooHigh && !amountNonPositive;

  return (
    <div>
      <Link to="/deals" className="back-link">
        ← All deals
      </Link>
      <DealSubnav dealId={dealId} />
      <header className="page-head">
        <h1 className="page-head__title">Withdrawal requests</h1>
      </header>

      {successBanner ? (
        <div className="alert alert--success" style={{ marginBottom: "1rem" }}>
          {successBanner}
        </div>
      ) : null}
      {pageError ? (
        <div className="alert alert--error" style={{ marginBottom: "1rem" }}>
          {pageError}
        </div>
      ) : null}

      {role === "concessionaire" ? (
        <div className={showForm ? "requests-grid" : "requests-single"}>
          <section className="card req-panel">
            <div className="req-panel__toolbar">
              <div>
                <h2 className="req-panel__title req-panel__title--conc">My Withdrawal Requests</h2>
                <p className="req-conc-sub">
                  <span>{dealName || dealId}</span>
                  <span className="req-conc-count-badge">{submittedCount} active</span>
                </p>
              </div>
              <button
                type="button"
                className="btn btn--primary"
                onClick={() => {
                  setShowForm(true);
                  setFormApiError("");
                  setSuccessBanner("");
                }}
              >
                New Request
              </button>
            </div>
            {loading ? (
              <p style={{ color: "var(--mongo-muted)", margin: 0 }}>Loading…</p>
            ) : concList.length === 0 ? (
              <p style={{ color: "var(--mongo-muted)", margin: 0 }}>No requests yet.</p>
            ) : (
              <div className="req-card-list">
                {concList.map((req) => {
                  const name = req.account_name || accountById.get(req.sub_account_id)?.account_name || "Account";
                  return (
                    <article key={req.request_id} id={`request-card-${req.request_id}`} className="req-card req-card--conc">
                      <div className="req-card__head">
                        <span className="req-card__account">{name}</span>
                        <span className={statusBadgeClass(req.status)}>{req.status.replace(/_/g, " ")}</span>
                      </div>
                      <div className="req-card__amount">{formatINR(req.amount)}</div>
                      <p className="req-card__purpose">{req.purpose_description}</p>
                      <p className="req-card__meta">{formatDateTime(req.submitted_at)}</p>
                    </article>
                  );
                })}
              </div>
            )}
          </section>

          {showForm ? (
            <section className="card req-panel">
              <h2 className="req-panel__title">New Withdrawal Request</h2>
              {formApiError ? <div className="alert alert--error req-form-error">{formApiError}</div> : null}

              <label className="summary-item__label" htmlFor="subacc">
                Sub-account
              </label>
              <select
                id="subacc"
                className="input-field"
                value={subAccountId}
                onChange={(e) => setSubAccountId(e.target.value)}
              >
                <option value="">Select…</option>
                {selectableAccounts.map((a) => (
                  <option key={a.account_id} value={a.account_id}>
                    {a.account_name} — Available: {formatINR(Number(a.current_balance) || 0)}
                  </option>
                ))}
              </select>
              {selectedAccount ? (
                <p className="req-muted-line">Available balance: {formatINR(available)}</p>
              ) : null}

              <label className="summary-item__label" htmlFor="amt">
                Amount
              </label>
              <input
                id="amt"
                className="input-field"
                type="number"
                min="0"
                step="1"
                placeholder="Enter amount in ₹"
                value={amountStr}
                onChange={(e) => setAmountStr(e.target.value)}
              />
              <p className="req-muted-line">Available: {formatINR(available)}</p>
              {amountTooHigh ? (
                <p className="req-inline-err">Exceeds available balance of {formatINR(available)}</p>
              ) : null}
              {amountNonPositive && amountStr !== "" ? (
                <p className="req-inline-err">Amount must be greater than zero</p>
              ) : null}

              <label className="summary-item__label" htmlFor="purpose">
                Purpose
              </label>
              <select
                id="purpose"
                className="input-field"
                value={purposeCode}
                onChange={(e) => setPurposeCode(e.target.value)}
              >
                {PURPOSE_OPTIONS.map((p) => (
                  <option key={p.code} value={p.code}>
                    {p.label}
                  </option>
                ))}
              </select>

              <label className="summary-item__label" htmlFor="desc">
                Description
              </label>
              <textarea
                id="desc"
                className="input-field"
                rows={4}
                value={purposeDescription}
                onChange={(e) => setPurposeDescription(e.target.value)}
                placeholder="Describe the purpose of this withdrawal..."
              />
              <p className="req-char-count">
                {descLen} / 10 min
                {descLen > 0 && descLen < 10 ? (
                  <span className="req-inline-err"> Please provide more detail (min 10 characters)</span>
                ) : null}
              </p>

              <label className="summary-item__label" htmlFor="inv">
                Invoice Reference (optional)
              </label>
              <input
                id="inv"
                className="input-field"
                value={invoiceRef}
                onChange={(e) => setInvoiceRef(e.target.value)}
                placeholder="Invoice number or reference (optional)"
              />

              <div className="req-form-footer">
                <button
                  type="button"
                  className="btn btn--ghost"
                  onClick={() => {
                    setShowForm(false);
                    resetForm();
                  }}
                >
                  Cancel
                </button>
                <button type="button" className="btn btn--primary" disabled={!formValid} onClick={openConfirmNew}>
                  Submit Request
                </button>
              </div>
            </section>
          ) : null}
        </div>
      ) : null}

      {role === "lenders_rep" ? (
        <section className="card req-lenders-section">
          <div className="req-lenders-head">
            <h2 className="req-panel__title">Pending Approval</h2>
            <span className="req-queue-badge">{lendersList.length}</span>
          </div>
          {loading ? (
            <p style={{ color: "var(--mongo-muted)", margin: 0 }}>Loading…</p>
          ) : lendersList.length === 0 ? (
            <div className="req-empty">
              <p className="req-empty__title">No pending requests</p>
              <p className="req-empty__sub">Submitted requests awaiting your approval will appear here</p>
            </div>
          ) : (
            <div className="req-lenders-list">
              {lendersList.map((req) => {
                const name = req.account_name || accountById.get(req.sub_account_id)?.account_name || "Account";
                return (
                  <article key={req.request_id} className="req-lenders-card">
                    <div className="req-lenders-card__main">
                      <div className="req-card__head">
                        <span className="req-card__account">{name}</span>
                        <span className={statusBadgeClass(req.status)}>{req.status.replace(/_/g, " ")}</span>
                      </div>
                      <div className="req-card__amount">{formatINR(req.amount)}</div>
                      <p className="req-card__purpose">{req.purpose_description}</p>
                      <p className="req-card__meta">
                        Requested by: {req.requested_by_name || "Concessionaire"}
                        {req.submitted_at ? ` · ${formatDateTime(req.submitted_at)}` : ""}
                      </p>
                      {req.invoice_reference ? (
                        <p className="req-card__meta">Invoice ref: {req.invoice_reference}</p>
                      ) : null}
                    </div>
                    <div className="req-lenders-card__actions">
                      <button type="button" className="btn btn--primary req-btn-approve" onClick={() => setDialog({ kind: "approve", req })}>
                        Approve
                      </button>
                      <button type="button" className="btn btn--reject-outline" onClick={() => setDialog({ kind: "reject", req })}>
                        Reject
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      ) : null}

      {role === "escrow_bank" ? (
        <section className="card req-lenders-section">
          <div className="req-lenders-head">
            <h2 className="req-panel__title">Approved — Awaiting Execution</h2>
            <span className="req-queue-badge">{escrowList.length}</span>
          </div>
          {loading ? (
            <p style={{ color: "var(--mongo-muted)", margin: 0 }}>Loading…</p>
          ) : escrowList.length === 0 ? (
            <div className="req-empty">
              <p className="req-empty__title">No approved requests awaiting execution</p>
            </div>
          ) : (
            <div className="req-lenders-list">
              {escrowList.map((req) => {
                const name = req.account_name || accountById.get(req.sub_account_id)?.account_name || "Account";
                return (
                  <article key={req.request_id} className="req-lenders-card req-escrow-card">
                    <div className="req-lenders-card__main">
                      <div className="req-card__head">
                        <span className="req-card__account">{name}</span>
                        <span className="req-status req-status--approved">APPROVED</span>
                      </div>
                      <div className="req-card__amount">{formatINR(req.amount)}</div>
                      <p className="req-card__purpose">{req.purpose_description}</p>
                      <p className="req-card__meta">
                        Approved by: {req.reviewed_by_name || "Lenders Rep"}
                        {req.reviewed_at ? ` · ${formatDateTime(req.reviewed_at)}` : ""}
                      </p>
                      {req.reviewer_comment ? (
                        <p className="req-reviewer-comment">{req.reviewer_comment}</p>
                      ) : null}
                      <button
                        type="button"
                        className="btn btn--primary req-btn-execute"
                        onClick={() => {
                          setExecModalError("");
                          setDialog({ kind: "execute", req });
                        }}
                      >
                        Execute Payment
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      ) : null}

      {role === "authority" ? (
        <section className="card">
          <h2 className="req-panel__title">All requests</h2>
          {loading ? (
            <p style={{ color: "var(--mongo-muted)", margin: 0 }}>Loading…</p>
          ) : authorityList.length === 0 ? (
            <p style={{ color: "var(--mongo-muted)", margin: 0 }}>No requests.</p>
          ) : (
            <div className="req-card-list">
              {authorityList.map((req) => {
                const name = req.account_name || accountById.get(req.sub_account_id)?.account_name || "Account";
                return (
                  <article key={req.request_id} className="req-card req-card--conc">
                    <div className="req-card__head">
                      <span className="req-card__account">{name}</span>
                      <span className={statusBadgeClass(req.status)}>{req.status.replace(/_/g, " ")}</span>
                    </div>
                    <div className="req-card__amount">{formatINR(req.amount)}</div>
                    <p className="req-card__purpose">{req.purpose_description}</p>
                    <p className="req-card__meta">{formatDateTime(req.submitted_at)}</p>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      ) : null}

      {role && !["concessionaire", "lenders_rep", "escrow_bank", "authority"].includes(role) ? (
        <section className="card">
          <p style={{ margin: 0, color: "var(--mongo-muted)" }}>Withdrawal requests are not available for this role.</p>
        </section>
      ) : null}

      {dialog?.kind === "confirmNew" ? (
        <div className="modal-overlay" role="presentation">
          <div className="modal-panel" role="dialog" aria-modal="true" aria-labelledby="confirm-new-title">
            <h2 id="confirm-new-title" className="modal-panel__title">
              Confirm Withdrawal Request
            </h2>
            <p style={{ color: "var(--mongo-text)", marginTop: 0, marginBottom: "0.5rem" }}>
              You are requesting {formatINR(amountNum)} from <strong>{selectedAccount?.account_name || "account"}</strong>.
            </p>
            <p style={{ color: "var(--mongo-text)", marginTop: 0 }}>
              For {purposeLabel(purposeCode)}. This will be sent to the Lenders&apos; Representative for approval.
            </p>
            <div className="modal-panel__actions">
              <button type="button" className="btn btn--ghost" onClick={() => setDialog(null)}>
                Cancel
              </button>
              <button type="button" className="btn btn--primary" onClick={submitNewRequest}>
                Confirm &amp; Submit
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {dialog?.kind === "approve" ? (
        <div className="modal-overlay" role="presentation">
          <div className="modal-panel" role="dialog" aria-modal="true">
            <h2 className="modal-panel__title">Approve Withdrawal Request</h2>
            <p style={{ color: "var(--mongo-text)", marginTop: 0 }}>
              Approving {formatINR(dialog.req.amount)} from{" "}
              {dialog.req.account_name || accountById.get(dialog.req.sub_account_id)?.account_name || "account"}.
            </p>
            <label className="summary-item__label" htmlFor="appr-c">
              Comment (optional)
            </label>
            <textarea
              id="appr-c"
              className="input-field"
              rows={3}
              value={approveComment}
              onChange={(e) => setApproveComment(e.target.value)}
              placeholder="Add approval note..."
            />
            <div className="modal-panel__actions">
              <button type="button" className="btn btn--ghost" onClick={() => setDialog(null)}>
                Cancel
              </button>
              <button type="button" className="btn btn--primary req-btn-approve" onClick={() => submitApprove(dialog.req)}>
                Confirm Approval
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {dialog?.kind === "reject" ? (
        <div className="modal-overlay" role="presentation">
          <div className="modal-panel" role="dialog" aria-modal="true">
            <h2 className="modal-panel__title">Reject Withdrawal Request</h2>
            <p style={{ color: "var(--mongo-text)", marginTop: 0 }}>
              Rejecting {formatINR(dialog.req.amount)} from{" "}
              {dialog.req.account_name || accountById.get(dialog.req.sub_account_id)?.account_name || "account"}
            </p>
            <label className="summary-item__label" htmlFor="rej-c">
              Reason for rejection (required)
            </label>
            <textarea
              id="rej-c"
              className="input-field"
              rows={3}
              value={rejectComment}
              onChange={(e) => setRejectComment(e.target.value)}
              placeholder="Required"
            />
            <div className="modal-panel__actions">
              <button type="button" className="btn btn--ghost" onClick={() => setDialog(null)}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn--reject-outline"
                disabled={!rejectComment.trim()}
                onClick={() => submitReject(dialog.req)}
              >
                Confirm Rejection
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {dialog?.kind === "execute" ? (
        <div className="modal-overlay" role="presentation">
          <div className="modal-panel" role="dialog" aria-modal="true">
            <h2 className="modal-panel__title">Execute Payment</h2>
            {execModalError ? <div className="alert alert--error">{execModalError}</div> : null}
            <p style={{ color: "var(--mongo-text)", marginTop: 0, marginBottom: "0.5rem", fontWeight: 700 }}>
              You are about to disburse {formatINR(dialog.req.amount)} from{" "}
              {dialog.req.account_name || accountById.get(dialog.req.sub_account_id)?.account_name || "account"}.
            </p>
            <p style={{ color: "var(--mongo-text)", marginTop: 0, fontWeight: 700 }}>
              This action is irreversible.
            </p>
            <div className="req-exec-summary">
              <p>
                <strong>Account:</strong> {dialog.req.account_name || accountById.get(dialog.req.sub_account_id)?.account_name}
              </p>
              <p>
                <strong>Amount:</strong> {formatINR(dialog.req.amount)}
              </p>
              <p>
                <strong>Purpose:</strong> {purposeLabel(dialog.req.purpose_code)}
              </p>
              <p>
                <strong>Approved by:</strong> {dialog.req.reviewed_by_name || "Lenders Rep"}
              </p>
            </div>
            <div className="modal-panel__actions">
              <button type="button" className="btn btn--ghost" onClick={() => { setDialog(null); setExecModalError(""); }}>
                Cancel
              </button>
              <button type="button" className="btn btn--primary req-btn-approve" onClick={() => submitExecute(dialog.req)}>
                Execute Now
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
