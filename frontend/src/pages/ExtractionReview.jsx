import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import DealSubnav from "../components/DealSubnav.jsx";
import { formatApiDetail } from "../utils/apiDetail.js";
import {
  EXTRACTION_FIELD_SPECS,
  ISO_DATE,
  fieldTone,
  getNested,
  setNested,
  waterfallTone,
} from "../utils/extractionReviewMeta.js";

const authHeader = () => ({ Authorization: `Bearer ${localStorage.getItem("access_token")}` });

const PARTY_ROLES = [
  ["concessionaire", "Concessionaire"],
  ["lenders_representative", "Lenders' representative"],
  ["escrow_bank", "Escrow bank"],
  ["authority", "Authority"],
];

function clone(o) {
  return o ? JSON.parse(JSON.stringify(o)) : {};
}

function normalizeDraft(raw) {
  const d = clone(raw);
  if (!Array.isArray(d.waterfall_rules)) d.waterfall_rules = [];
  if (!d.parties || typeof d.parties !== "object") d.parties = {};
  for (const [role] of PARTY_ROLES) {
    const p = d.parties[role];
    d.parties[role] =
      p && typeof p === "object"
        ? { name: p.name ?? "", registered_address: p.registered_address ?? "", hereinafter: p.hereinafter ?? "" }
        : { name: "", registered_address: "", hereinafter: "" };
  }
  if (!d.key_dates || typeof d.key_dates !== "object") d.key_dates = {};
  if (!d.project || typeof d.project !== "object") d.project = {};
  d.project.name = d.project.name ?? "";
  d.project.description = d.project.description ?? "";
  d.project.sector = d.project.sector ?? "";
  d.project.currency = d.project.currency ?? "INR";
  if (d.project.total_project_cost == null) d.project.total_project_cost = null;
  if (!d.cure_periods || typeof d.cure_periods !== "object") d.cure_periods = {};
  if (!d.notification_rules || typeof d.notification_rules !== "object") d.notification_rules = {};
  if (!d.extraction_confidence || typeof d.extraction_confidence !== "object") d.extraction_confidence = {};
  if (!d.field_signoffs || typeof d.field_signoffs !== "object") d.field_signoffs = {};
  return d;
}

function patchPayload(draft) {
  return {
    parties: draft.parties,
    key_dates: draft.key_dates,
    project: draft.project,
    waterfall_rules: draft.waterfall_rules,
    cure_periods: draft.cure_periods,
    notification_rules: draft.notification_rules,
    extraction_confidence: draft.extraction_confidence,
    field_signoffs: draft.field_signoffs || {},
  };
}

function stripFieldSignoff(obj, path) {
  if (obj.field_signoffs && typeof obj.field_signoffs === "object") delete obj.field_signoffs[path];
}

function clearWaterfallFieldSignoffs(obj) {
  if (!obj.field_signoffs || typeof obj.field_signoffs !== "object") return;
  for (const k of Object.keys(obj.field_signoffs)) {
    if (k === "waterfall_rules" || k.startsWith("waterfall_rules.")) delete obj.field_signoffs[k];
  }
}

function fieldLabelId(path) {
  return `ex-field-${path.replace(/[^a-zA-Z0-9_-]/g, "-")}`;
}

function FieldActions({ path, signed, disabled, signing, onEdit, onToggleAccept }) {
  return (
    <div className="review-field__actions">
      <button type="button" className="btn btn--ghost btn--compact" onClick={() => onEdit(path)} disabled={disabled}>
        Edit
      </button>
      <button
        type="button"
        className={signed ? "btn btn--compact btn--accept-on" : "btn btn--primary btn--compact"}
        onClick={() => onToggleAccept(path)}
        disabled={disabled || signing}
      >
        {signed ? "Accepted" : "Accept"}
      </button>
    </div>
  );
}

export default function ExtractionReview() {
  const { dealId } = useParams();
  const nav = useNavigate();
  const role = typeof localStorage !== "undefined" ? localStorage.getItem("user_role") : null;
  const isEscrow = role === "escrow_bank";

  const [dealName, setDealName] = useState("");
  const [dealStatus, setDealStatus] = useState("");
  const [reviewStatus, setReviewStatus] = useState("");
  const [draft, setDraft] = useState(null);
  const [loadErr, setLoadErr] = useState("");
  const [saveMsg, setSaveMsg] = useState("");
  const [saveErr, setSaveErr] = useState("");
  const [validationErrors, setValidationErrors] = useState([]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [signingPath, setSigningPath] = useState(null);
  const fieldRefs = useRef({});
  const draftRef = useRef(null);
  draftRef.current = draft;

  const load = useCallback(async () => {
    setLoadErr("");
    setLoading(true);
    try {
      const [dr, dealR] = await Promise.all([
        fetch(`/api/deals/${dealId}/extraction`, { headers: authHeader() }),
        fetch(`/api/deals/${dealId}`, { headers: authHeader() }),
      ]);
      if (!dealR.ok) {
        setLoadErr("Could not load deal.");
        return;
      }
      const deal = await dealR.json();
      setDealName(deal.deal_name || dealId);
      setDealStatus(deal.status || "");
      if (!dr.ok) {
        setLoadErr("Could not load extraction.");
        return;
      }
      const data = await dr.json();
      setReviewStatus(data.extraction_review_status || "");
      const raw = data.extraction_draft;
      if (!raw) {
        setDraft(null);
        return;
      }
      setDraft(normalizeDraft(raw));
    } finally {
      setLoading(false);
    }
  }, [dealId]);

  useEffect(() => {
    load();
  }, [load]);

  const refreshValidation = useCallback(
    async (body) => {
      const r = await fetch(`/api/deals/${dealId}/extraction/validate`, {
        method: "POST",
        headers: { ...authHeader(), "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!r.ok) return;
      const j = await r.json();
      setValidationErrors(Array.isArray(j.errors) ? j.errors : []);
    },
    [dealId],
  );

  useEffect(() => {
    if (!draft || !isEscrow) return;
    const t = setTimeout(() => {
      refreshValidation(patchPayload(draft));
    }, 400);
    return () => clearTimeout(t);
  }, [draft, dealId, isEscrow, refreshValidation]);

  const wfClass = useMemo(() => {
    if (!draft) return "";
    const t = waterfallTone(draft);
    if (t === "blocking") return "review-field review-field--blocking";
    return "review-field";
  }, [draft]);

  const focusField = useCallback((path) => {
    const el = fieldRefs.current[path];
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "nearest" });
      el.focus();
    }
  }, []);

  const toggleFieldAccept = useCallback(
    async (path) => {
      const d = draftRef.current;
      if (!d || !isEscrow) return;
      setSaveErr("");
      const next = clone(d);
      if (!next.field_signoffs) next.field_signoffs = {};
      if (next.field_signoffs[path]) delete next.field_signoffs[path];
      else next.field_signoffs[path] = true;
      setSigningPath(path);
      try {
        const r = await fetch(`/api/deals/${dealId}/extraction`, {
          method: "PATCH",
          headers: { ...authHeader(), "Content-Type": "application/json" },
          body: JSON.stringify(patchPayload(next)),
        });
        const data = await r.json().catch(() => ({}));
        if (!r.ok) {
          setSaveErr(formatApiDetail(data.detail) || "Could not update field sign-off");
          return;
        }
        setDraft(normalizeDraft(data.extraction_draft));
      } finally {
        setSigningPath(null);
      }
    },
    [dealId, isEscrow],
  );

  const updatePath = (path, value) => {
    setDraft((prev) => {
      if (!prev) return prev;
      const next = clone(prev);
      setNested(next, path, value);
      stripFieldSignoff(next, path);
      return next;
    });
  };

  const updateWaterfallRow = (index, key, value) => {
    setDraft((prev) => {
      if (!prev) return prev;
      const next = clone(prev);
      clearWaterfallFieldSignoffs(next);
      const rows = [...(next.waterfall_rules || [])];
      const row = { ...(rows[index] || {}) };
      if (key === "priority") {
        const n = parseInt(String(value), 10);
        row.priority = Number.isFinite(n) ? n : row.priority ?? index + 1;
      } else if (key === "account_type") {
        row.account_type = value;
      } else {
        row.description = value;
      }
      rows[index] = row;
      next.waterfall_rules = rows;
      return next;
    });
  };

  const addWaterfallRule = () => {
    setDraft((prev) => {
      if (!prev) return prev;
      const next = clone(prev);
      clearWaterfallFieldSignoffs(next);
      const rows = [...(next.waterfall_rules || [])];
      rows.push({
        priority: rows.length + 1,
        account_type: "TAXES",
        description: "",
      });
      next.waterfall_rules = rows;
      return next;
    });
  };

  const removeWaterfallRule = (index) => {
    setDraft((prev) => {
      if (!prev) return prev;
      const next = clone(prev);
      clearWaterfallFieldSignoffs(next);
      next.waterfall_rules = (next.waterfall_rules || []).filter((_, i) => i !== index);
      return next;
    });
  };

  const save = async () => {
    if (!draft || !isEscrow) return;
    setSaveErr("");
    setSaveMsg("");
    setBusy(true);
    try {
      const r = await fetch(`/api/deals/${dealId}/extraction`, {
        method: "PATCH",
        headers: { ...authHeader(), "Content-Type": "application/json" },
        body: JSON.stringify(patchPayload(draft)),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setSaveErr(formatApiDetail(data.detail) || "Save failed");
        return;
      }
      setDraft(normalizeDraft(data.extraction_draft));
      setReviewStatus("REVIEWED");
      setSaveMsg("Saved. Review status set to REVIEWED.");
    } finally {
      setBusy(false);
    }
  };

  const approve = async () => {
    if (!draft || !isEscrow) return;
    setSaveErr("");
    setSaveMsg("");
    setBusy(true);
    try {
      const valR = await fetch(`/api/deals/${dealId}/extraction/validate`, {
        method: "POST",
        headers: { ...authHeader(), "Content-Type": "application/json" },
        body: JSON.stringify(patchPayload(draft)),
      });
      const valJ = await valR.json().catch(() => ({}));
      if (valJ.errors?.length) {
        setSaveErr(valJ.errors.join(" · "));
        return;
      }
      const patchR = await fetch(`/api/deals/${dealId}/extraction`, {
        method: "PATCH",
        headers: { ...authHeader(), "Content-Type": "application/json" },
        body: JSON.stringify(patchPayload(draft)),
      });
      if (!patchR.ok) {
        const j = await patchR.json().catch(() => ({}));
        setSaveErr(formatApiDetail(j.detail) || "Save before approve failed");
        return;
      }
      const r = await fetch(`/api/deals/${dealId}/extraction/approve`, {
        method: "POST",
        headers: authHeader(),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) {
        const detail = j.detail;
        setSaveErr(
          Array.isArray(detail) ? detail.join(" · ") : formatApiDetail(detail) || "Approve failed",
        );
        return;
      }
      setSaveMsg(`Approved — ${j.sub_accounts_created ?? 0} sub-account(s) created. Deal is PENDING_ACTIVATION.`);
      await load();
      nav(`/deals/${dealId}/overview`);
    } finally {
      setBusy(false);
    }
  };

  if (!isEscrow) {
    return (
      <div>
        <Link to="/deals" className="back-link">
          ← All deals
        </Link>
        <DealSubnav dealId={dealId} />
        <p className="alert alert--error">Only the escrow bank role can review and edit extraction.</p>
      </div>
    );
  }

  if (loading) {
    return (
      <div>
        <Link to={`/deals/${dealId}/overview`} className="back-link">
          ← Deal overview
        </Link>
        <DealSubnav dealId={dealId} />
        <p style={{ color: "var(--mongo-muted)" }}>Loading extraction…</p>
      </div>
    );
  }

  if (loadErr) {
    return (
      <div>
        <Link to={`/deals/${dealId}/overview`} className="back-link">
          ← Deal overview
        </Link>
        <DealSubnav dealId={dealId} />
        <p className="alert alert--error">{loadErr}</p>
      </div>
    );
  }

  if (draft === null && !loadErr) {
    return (
      <div>
        <Link to={`/deals/${dealId}/overview`} className="back-link">
          ← Deal overview
        </Link>
        <DealSubnav dealId={dealId} />
        <header className="page-head">
          <h1 className="page-head__title">Extraction review</h1>
          <p style={{ color: "var(--mongo-muted)" }}>No extraction draft yet. Ingest a PDF from the deal overview first.</p>
        </header>
      </div>
    );
  }

  const blockingCount = validationErrors.length;
  const canTryApprove = dealStatus === "DRAFT" && reviewStatus !== "APPROVED" && blockingCount === 0;

  return (
    <div>
      <Link to={`/deals/${dealId}/overview`} className="back-link">
        ← Deal overview
      </Link>
      <DealSubnav dealId={dealId} />

      <header className="page-head">
        <h1 className="page-head__title">Extraction review</h1>
        <p className="page-head__row" style={{ color: "var(--mongo-muted)", fontSize: "0.9rem" }}>
          {dealName} · {dealStatus}
          {reviewStatus ? ` · Review: ${reviewStatus}` : ""}
        </p>
      </header>

      <p className="review-lead">
        Required gaps and invalid dates are highlighted in <span className="review-hint review-hint--amber">amber</span>
        . Each field has <strong>Edit</strong> (focus the control) and <strong>Accept</strong> (record that you reviewed
        it; editing clears Accept for that field). Optional empty fields use a muted style. Dates must be{" "}
        <code>YYYY-MM-DD</code>. Waterfall: use Accept per row when that rule is correct.
      </p>

      {validationErrors.length ? (
        <div className="alert alert--error review-validation-banner" role="status">
          <strong>Blocks approval:</strong> {validationErrors.join(" · ")}
        </div>
      ) : (
        <div className="alert alert--success review-validation-banner">Draft passes validation rules.</div>
      )}

      {saveErr ? <div className="alert alert--error">{saveErr}</div> : null}
      {saveMsg ? <div className="alert alert--success">{saveMsg}</div> : null}

      <section className="card review-card">
        <h2 className="card__title">Parties</h2>
        {PARTY_ROLES.map(([role, title]) => (
          <div key={role} className="review-party-block">
            <h3 className="review-party-title">{title}</h3>
            {EXTRACTION_FIELD_SPECS.filter((s) => s.path.startsWith(`parties.${role}.`)).map((spec) => {
              const tone = fieldTone(spec, draft);
              const wrapBase =
                tone === "blocking"
                  ? "review-field review-field--blocking"
                  : tone === "optional"
                    ? "review-field review-field--optional"
                    : tone === "optional-warn"
                      ? "review-field review-field--optional-warn"
                      : "review-field";
              const signed = !!(draft.field_signoffs && draft.field_signoffs[spec.path]);
              const wrap = `${wrapBase}${signed ? " review-field--signed" : ""}`;
              const v = getNested(draft, spec.path);
              const lid = fieldLabelId(spec.path);
              return (
                <div key={spec.path} className={wrap}>
                  <div className="review-field__head">
                    <span className="review-field__label" id={lid}>
                      {spec.label}
                    </span>
                    <FieldActions
                      path={spec.path}
                      signed={signed}
                      disabled={busy}
                      signing={signingPath === spec.path}
                      onEdit={focusField}
                      onToggleAccept={toggleFieldAccept}
                    />
                  </div>
                  <textarea
                    ref={(el) => {
                      fieldRefs.current[spec.path] = el;
                    }}
                    className="input-field review-input"
                    rows={spec.path.endsWith("address") ? 3 : 2}
                    value={v == null ? "" : String(v)}
                    onChange={(e) => updatePath(spec.path, e.target.value || null)}
                    disabled={busy}
                    aria-labelledby={lid}
                  />
                </div>
              );
            })}
          </div>
        ))}
      </section>

      <section className="card review-card">
        <h2 className="card__title">Dates &amp; project</h2>
        {EXTRACTION_FIELD_SPECS.filter(
          (s) => s.path.startsWith("key_dates.") || s.path.startsWith("project."),
        ).map((spec) => {
          const tone = fieldTone(spec, draft);
          const wrapBase =
            tone === "blocking"
              ? "review-field review-field--blocking"
              : tone === "optional"
                ? "review-field review-field--optional"
                : tone === "optional-warn"
                  ? "review-field review-field--optional-warn"
                  : "review-field";
          const signed = !!(draft.field_signoffs && draft.field_signoffs[spec.path]);
          const wrap = `${wrapBase}${signed ? " review-field--signed" : ""}`;
          const v = getNested(draft, spec.path);
          const lid = fieldLabelId(spec.path);
          if (spec.kind === "date") {
            const dv = v != null && v !== "" ? String(v).slice(0, 10) : "";
            return (
              <div key={spec.path} className={wrap}>
                <div className="review-field__head">
                  <span className="review-field__label" id={lid}>
                    {spec.label}
                  </span>
                  <FieldActions
                    path={spec.path}
                    signed={signed}
                    disabled={busy}
                    signing={signingPath === spec.path}
                    onEdit={focusField}
                    onToggleAccept={toggleFieldAccept}
                  />
                </div>
                <input
                  ref={(el) => {
                    fieldRefs.current[spec.path] = el;
                  }}
                  type="date"
                  className="input-field review-input"
                  value={ISO_DATE.test(dv) ? dv : ""}
                  onChange={(e) => updatePath(spec.path, e.target.value || null)}
                  disabled={busy}
                  aria-labelledby={lid}
                />
              </div>
            );
          }
          if (spec.kind === "number") {
            return (
              <div key={spec.path} className={wrap}>
                <div className="review-field__head">
                  <span className="review-field__label" id={lid}>
                    {spec.label}
                  </span>
                  <FieldActions
                    path={spec.path}
                    signed={signed}
                    disabled={busy}
                    signing={signingPath === spec.path}
                    onEdit={focusField}
                    onToggleAccept={toggleFieldAccept}
                  />
                </div>
                <input
                  ref={(el) => {
                    fieldRefs.current[spec.path] = el;
                  }}
                  type="text"
                  className="input-field review-input"
                  inputMode="decimal"
                  value={v == null ? "" : String(v)}
                  onChange={(e) => {
                    const raw = e.target.value.trim();
                    if (raw === "") updatePath(spec.path, null);
                    else {
                      const n = parseFloat(raw.replace(/,/g, ""));
                      updatePath(spec.path, Number.isFinite(n) ? n : raw);
                    }
                  }}
                  disabled={busy}
                  aria-labelledby={lid}
                />
              </div>
            );
          }
          return (
            <div key={spec.path} className={wrap}>
              <div className="review-field__head">
                <span className="review-field__label" id={lid}>
                  {spec.label}
                </span>
                <FieldActions
                  path={spec.path}
                  signed={signed}
                  disabled={busy}
                  signing={signingPath === spec.path}
                  onEdit={focusField}
                  onToggleAccept={toggleFieldAccept}
                />
              </div>
              <input
                ref={(el) => {
                  fieldRefs.current[spec.path] = el;
                }}
                type="text"
                className="input-field review-input"
                value={v == null ? "" : String(v)}
                onChange={(e) => updatePath(spec.path, e.target.value || null)}
                disabled={busy}
                aria-labelledby={lid}
              />
            </div>
          );
        })}
        {(() => {
          const cpath = "project.currency";
          const signed = !!(draft.field_signoffs && draft.field_signoffs[cpath]);
          const wrap = `review-field${signed ? " review-field--signed" : ""}`;
          const lid = fieldLabelId(cpath);
          return (
            <div className={wrap}>
              <div className="review-field__head">
                <span className="review-field__label" id={lid}>
                  Project currency
                </span>
                <FieldActions
                  path={cpath}
                  signed={signed}
                  disabled={busy}
                  signing={signingPath === cpath}
                  onEdit={focusField}
                  onToggleAccept={toggleFieldAccept}
                />
              </div>
              <input
                ref={(el) => {
                  fieldRefs.current[cpath] = el;
                }}
                className="input-field review-input"
                value={draft.project?.currency ?? ""}
                onChange={(e) => updatePath("project.currency", e.target.value || "INR")}
                disabled={busy}
                aria-labelledby={lid}
              />
            </div>
          );
        })()}
      </section>

      <section className="card review-card">
        <h2 className="card__title">Cure periods &amp; notifications</h2>
        {EXTRACTION_FIELD_SPECS.filter((s) => s.path.startsWith("cure_periods.") || s.path.startsWith("notification_rules.")).map((spec) => {
          const tone = fieldTone(spec, draft);
          const wrapBase =
            tone === "blocking"
              ? "review-field review-field--blocking"
              : tone === "optional"
                ? "review-field review-field--optional"
                : tone === "optional-warn"
                  ? "review-field review-field--optional-warn"
                  : "review-field";
          const signed = !!(draft.field_signoffs && draft.field_signoffs[spec.path]);
          const wrap = `${wrapBase}${signed ? " review-field--signed" : ""}`;
          const v = getNested(draft, spec.path);
          const lid = fieldLabelId(spec.path);
          return (
            <div key={spec.path} className={wrap}>
              <div className="review-field__head">
                <span className="review-field__label" id={lid}>
                  {spec.label}
                </span>
                <FieldActions
                  path={spec.path}
                  signed={signed}
                  disabled={busy}
                  signing={signingPath === spec.path}
                  onEdit={focusField}
                  onToggleAccept={toggleFieldAccept}
                />
              </div>
              <input
                ref={(el) => {
                  fieldRefs.current[spec.path] = el;
                }}
                className="input-field review-input"
                type="text"
                inputMode="numeric"
                value={v == null ? "" : String(v)}
                onChange={(e) => {
                  const raw = e.target.value.trim();
                  if (raw === "") updatePath(spec.path, null);
                  else if (/^-?\d+$/.test(raw)) updatePath(spec.path, parseInt(raw, 10));
                  else updatePath(spec.path, raw);
                }}
                disabled={busy}
                aria-labelledby={lid}
              />
            </div>
          );
        })}
      </section>

      <section className="card review-card">
        <h2 className="card__title">Waterfall rules</h2>
        <p className="extract-q-block__lead" style={{ marginTop: 0 }}>
          Add or remove rows. Each rule needs a description; priority sets order (1 first). Account type should match
          your waterfall vocabulary (e.g. TAXES, AUTHORITY_PAYMENT).
        </p>
        <div className={wfClass}>
          {(draft.waterfall_rules || []).map((row, i) => {
            const wpath = `waterfall_rules.${i}`;
            const signed = !!(draft.field_signoffs && draft.field_signoffs[wpath]);
            const rowWrap = `review-waterfall-row${signed ? " review-waterfall-row--signed" : ""}`;
            const lid = fieldLabelId(wpath);
            return (
              <div key={`wf-${i}`} className={rowWrap}>
                <div className="review-waterfall-row__toolbar">
                  <span className="review-field__label" style={{ marginBottom: 0 }}>
                    Rule {i + 1}
                  </span>
                  <FieldActions
                    path={wpath}
                    signed={signed}
                    disabled={busy}
                    signing={signingPath === wpath}
                    onEdit={focusField}
                    onToggleAccept={toggleFieldAccept}
                  />
                </div>
                <div className="review-waterfall-row__inner">
                  <label>
                    <span className="review-field__label">Priority</span>
                    <input
                      className="input-field review-input review-input--narrow"
                      type="text"
                      inputMode="numeric"
                      value={row.priority ?? ""}
                      onChange={(e) => updateWaterfallRow(i, "priority", e.target.value)}
                      disabled={busy}
                    />
                  </label>
                  <label>
                    <span className="review-field__label">Account type</span>
                    <input
                      className="input-field review-input"
                      value={row.account_type ?? ""}
                      onChange={(e) => updateWaterfallRow(i, "account_type", e.target.value)}
                      disabled={busy}
                    />
                  </label>
                  <label>
                    <span className="review-field__label" id={lid}>
                      Description
                    </span>
                    <textarea
                      ref={(el) => {
                        fieldRefs.current[wpath] = el;
                      }}
                      className="input-field review-input"
                      rows={2}
                      value={row.description ?? ""}
                      onChange={(e) => updateWaterfallRow(i, "description", e.target.value)}
                      disabled={busy}
                      aria-labelledby={lid}
                    />
                  </label>
                  <button type="button" className="btn btn--ghost review-remove-btn" onClick={() => removeWaterfallRule(i)} disabled={busy}>
                    Remove
                  </button>
                </div>
              </div>
            );
          })}
        </div>
        <button type="button" className="btn btn--ghost" style={{ marginTop: "0.75rem" }} onClick={addWaterfallRule} disabled={busy}>
          Add rule
        </button>
      </section>

      <div className="review-actions">
        <button type="button" className="btn btn--primary" onClick={save} disabled={busy || !draft}>
          Save changes
        </button>
        <button
          type="button"
          className="btn btn--primary"
          onClick={approve}
          disabled={busy || !draft || !canTryApprove}
          title={!canTryApprove ? "Fix validation errors or wrong deal status before approving." : ""}
        >
          Approve extraction
        </button>
      </div>
    </div>
  );
}
