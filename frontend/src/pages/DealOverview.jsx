import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import DealSubnav from "../components/DealSubnav.jsx";
import { formatApiDetail } from "../utils/apiDetail.js";
import { consumeIngestSse } from "../utils/ingestStream.js";

const authHeader = () => ({ Authorization: `Bearer ${localStorage.getItem("access_token")}` });

/** Must match backend `stage` ids in services/ingest_service.py */
const INGEST_PIPELINE = [
  { id: "receive", label: "Save PDF to disk" },
  { id: "parse_pdf", label: "Extract text from PDF" },
  { id: "chunk", label: "Split into chunks" },
  { id: "clear_chunks", label: "Remove prior chunk vectors" },
  { id: "embed", label: "Embed with Voyage AI" },
  { id: "store", label: "Store chunks in MongoDB" },
  { id: "deal_update", label: "Update deal metadata" },
  { id: "discard_pdf", label: "Delete temporary PDF" },
  { id: "extract", label: "Run LLM field extraction" },
];

function statusBadgeClass(status) {
  if (status === "DRAFT") return "badge badge--draft";
  if (status === "PENDING_ACTIVATION") return "badge badge--pending";
  if (status === "ACTIVE") return "badge badge--active";
  return "badge badge--default";
}

function stepIcon(phase) {
  if (phase === "running") return "…";
  if (phase === "done") return "✓";
  if (phase === "error") return "!";
  return "○";
}

function formatMeta(meta) {
  if (meta == null) return null;
  try {
    const s = JSON.stringify(meta);
    return s.length > 120 ? `${s.slice(0, 120)}…` : s;
  } catch {
    return String(meta);
  }
}

function confidenceBadgeClass(conf) {
  if (conf === "found") return "badge badge--active";
  if (conf === "not_found") return "badge badge--draft";
  if (conf === "invalid_date") return "badge badge--pending";
  return "badge badge--default";
}

function formatParsedExtractionValue(v) {
  if (v === null || v === undefined) return "null";
  if (typeof v === "object") {
    try {
      return JSON.stringify(v, null, 2);
    } catch {
      return String(v);
    }
  }
  return String(v);
}

export default function DealOverview() {
  const { dealId } = useParams();
  const [deal, setDeal] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [file, setFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadMsg, setUploadMsg] = useState(null);
  const [uploadErr, setUploadErr] = useState("");
  const [drag, setDrag] = useState(false);
  const [ingestLog, setIngestLog] = useState([]);
  const [ingestPhases, setIngestPhases] = useState({});
  /** Per-field extraction progress (SSE stage `extract_question`) */
  const [extractionByField, setExtractionByField] = useState({});
  const inputRef = useRef(null);
  const logEndRef = useRef(null);

  const isEscrowBank =
    typeof localStorage !== "undefined" && localStorage.getItem("user_role") === "escrow_bank";

  const [accounts, setAccounts] = useState([]);
  const [balanceDraft, setBalanceDraft] = useState({});
  const [setupErr, setSetupErr] = useState("");
  const [setupBusy, setSetupBusy] = useState(false);
  const [setupOkMsg, setSetupOkMsg] = useState("");
  const [activateBusy, setActivateBusy] = useState(false);
  const [activateErr, setActivateErr] = useState("");

  const loadDeal = useCallback(async () => {
    setLoadError("");
    const r = await fetch(`/api/deals/${dealId}`, { headers: authHeader() });
    if (!r.ok) {
      setLoadError("Could not load deal.");
      return;
    }
    setDeal(await r.json());
  }, [dealId]);

  useEffect(() => {
    loadDeal();
  }, [loadDeal]);

  useEffect(() => {
    setAccounts([]);
  }, [dealId]);

  const loadAccounts = useCallback(async () => {
    const r = await fetch(`/api/deals/${dealId}/accounts`, { headers: authHeader() });
    if (!r.ok) return;
    setAccounts(await r.json());
  }, [dealId]);

  useEffect(() => {
    if (!deal || deal.status !== "PENDING_ACTIVATION" || !isEscrowBank) return;
    loadAccounts();
  }, [deal?.status, dealId, isEscrowBank, loadAccounts]);

  useEffect(() => {
    if (!accounts.length) return;
    const next = {};
    for (const a of accounts) {
      if (a.is_master || a.account_type === "DISTRIBUTION") continue;
      next[a.account_id] = a.required_balance != null ? String(a.required_balance) : "";
    }
    setBalanceDraft(next);
  }, [accounts]);

  useEffect(() => {
    if (ingestLog.length === 0) return;
    const last = ingestLog[ingestLog.length - 1];
    // Per-field extraction streams many events; auto-scrolling the log on each one
    // fights the user when reading the extraction question list above the log.
    if (last?.stage === "extract_question") return;
    logEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [ingestLog]);

  const onPickFile = (f) => {
    setUploadErr("");
    setUploadMsg(null);
    if (f && f.name.toLowerCase().endsWith(".pdf")) {
      setFile(f);
      setIngestLog([]);
      setIngestPhases({});
      setExtractionByField({});
    } else if (f) setUploadErr("Please choose a PDF file.");
    else setFile(null);
  };

  const submitIngest = async () => {
    if (!file) return;
    setUploading(true);
    setUploadErr("");
    setUploadMsg(null);
    setIngestLog([]);
    setExtractionByField({});
    setIngestPhases(
      Object.fromEntries(INGEST_PIPELINE.map((p) => [p.id, { phase: "pending", message: "", meta: null }])),
    );

    const fd = new FormData();
    fd.append("file", file);
    const url = `/api/deals/${dealId}/ingest?stream=1`;

    try {
      const r = await fetch(url, {
        method: "POST",
        headers: authHeader(),
        body: fd,
      });

      if (!r.ok) {
        const data = await r.json().catch(() => ({}));
        setUploadErr(formatApiDetail(data.detail) || r.statusText || "Upload failed");
        return;
      }

      const ct = r.headers.get("content-type") || "";
      if (!ct.includes("text/event-stream") && !ct.includes("text/plain")) {
        setUploadErr("Unexpected response from server (expected event stream).");
        return;
      }

      let streamError = null;
      let completeResult = null;

      await consumeIngestSse(r, (ev) => {
        setIngestLog((L) => [...L.slice(-100), { t: new Date().toISOString(), ...ev }]);

        if (ev.stage === "error") {
          streamError = ev.message || "Ingest failed";
          setIngestPhases((m) => {
            const n = { ...m };
            for (const p of INGEST_PIPELINE) {
              if (n[p.id]?.phase === "running") {
                n[p.id] = { ...n[p.id], phase: "error", message: ev.message || n[p.id].message };
                break;
              }
            }
            return n;
          });
          return;
        }

        if (ev.stage === "complete" && ev.result) {
          completeResult = ev.result;
          setIngestPhases((m) => {
            const n = { ...m };
            for (const p of INGEST_PIPELINE) {
              const cur = n[p.id] || { phase: "pending", message: "", meta: null };
              n[p.id] = { ...cur, phase: cur.phase === "error" ? "error" : "done" };
            }
            return n;
          });
          return;
        }

        if (ev.stage === "extract_question" && ev.field) {
          setExtractionByField((prev) => {
            const cur = prev[ev.field] || {};
            return {
              ...prev,
              [ev.field]: {
                field: ev.field,
                question: ev.question ?? cur.question ?? "",
                index: ev.index ?? cur.index,
                total: ev.total ?? cur.total,
                phase:
                  ev.status === "running"
                    ? "running"
                    : ev.status === "done"
                      ? "done"
                      : cur.phase || "pending",
                confidence: ev.confidence !== undefined ? ev.confidence : cur.confidence,
                message: ev.message != null ? ev.message : cur.message,
                chunks: ev.chunks != null ? ev.chunks : cur.chunks,
                llmRaw: ev.llm_raw != null ? ev.llm_raw : cur.llmRaw,
                parsedValue: ev.parsed_value !== undefined ? ev.parsed_value : cur.parsedValue,
                jsonParseError:
                  ev.json_parse_error !== undefined ? ev.json_parse_error : cur.jsonParseError,
              },
            };
          });
          return;
        }

        if (!INGEST_PIPELINE.some((p) => p.id === ev.stage)) return;

        setIngestPhases((m) => ({
          ...m,
          [ev.stage]: {
            phase:
              ev.status === "running"
                ? "running"
                : ev.status === "done"
                  ? "done"
                  : m[ev.stage]?.phase || "pending",
            message: ev.message != null ? ev.message : m[ev.stage]?.message || "",
            meta: ev.meta !== undefined ? ev.meta : m[ev.stage]?.meta,
          },
        }));
      });

      if (streamError) {
        setUploadErr(streamError);
      } else if (completeResult) {
        setUploadMsg(
          `Ingest complete — ${completeResult.chunk_count ?? 0} chunks indexed. Extraction draft is ready for review.`,
        );
        setFile(null);
        if (inputRef.current) inputRef.current.value = "";
        await loadDeal();
      } else {
        setUploadErr("Connection closed before ingest finished.");
      }
    } catch (e) {
      setUploadErr(e.message || "Network error");
    } finally {
      setUploading(false);
    }
  };

  if (loadError) {
    return (
      <div>
        <Link to="/deals" className="back-link">
          ← All deals
        </Link>
        <p className="alert alert--error">{loadError}</p>
      </div>
    );
  }

  if (!deal) {
    return (
      <div className="page-head">
        <p style={{ color: "var(--mongo-muted)" }}>Loading deal…</p>
      </div>
    );
  }

  const canIngest = deal.status === "DRAFT";
  const showIngestFlow = canIngest && (uploading || ingestLog.length > 0);
  const extractionRows = Object.values(extractionByField).sort(
    (a, b) => (a.index || 0) - (b.index || 0),
  );

  const editableSubAccounts = accounts.filter((a) => !a.is_master && a.account_type !== "DISTRIBUTION");
  /** Go Live is allowed when there is nothing to configure, or every editable row has required_balance saved. */
  const subAccountsConfigured =
    accounts.length > 0 &&
    (editableSubAccounts.length === 0 ||
      editableSubAccounts.every(
        (a) => a.required_balance != null && Number.isFinite(Number(a.required_balance)),
      ));

  const submitSubAccountSetup = async (e) => {
    e.preventDefault();
    setSetupErr("");
    setSetupOkMsg("");
    setSetupBusy(true);
    try {
      const updates = [];
      for (const a of editableSubAccounts) {
        const raw = (balanceDraft[a.account_id] ?? "").trim().replace(/,/g, "");
        if (raw === "") {
          setSetupErr(`Enter a required balance for ${a.account_name || a.account_type}.`);
          return;
        }
        const n = parseFloat(raw);
        if (!Number.isFinite(n) || n < 0) {
          setSetupErr(`Invalid amount for ${a.account_name || a.account_type}.`);
          return;
        }
        updates.push({ account_id: a.account_id, required_balance: n });
      }
      const r = await fetch(`/api/deals/${dealId}/accounts/bulk-update`, {
        method: "PATCH",
        headers: { ...authHeader(), "Content-Type": "application/json" },
        body: JSON.stringify(updates),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setSetupErr(formatApiDetail(data.detail) || "Could not save balances");
        return;
      }
      setSetupOkMsg(
        `Saved ${data.updated ?? updates.length} required balance(s). Master and Distribution remain ₹0.`,
      );
      await loadAccounts();
      await loadDeal();
    } finally {
      setSetupBusy(false);
    }
  };

  const activateDeal = async () => {
    setActivateErr("");
    setActivateBusy(true);
    try {
      const r = await fetch(`/api/deals/${dealId}/activate`, { method: "POST", headers: authHeader() });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        setActivateErr(formatApiDetail(data.detail) || "Activation failed");
        return;
      }
      await loadDeal();
    } finally {
      setActivateBusy(false);
    }
  };

  return (
    <div>
      <Link to="/deals" className="back-link">
        ← All deals
      </Link>

      <DealSubnav dealId={dealId} />

      <header className="page-head">
        <h1 className="page-head__title">{deal.deal_name}</h1>
        <div className="page-head__row">
          <span className={statusBadgeClass(deal.status)}>{deal.status.replace(/_/g, " ")}</span>
          {deal.ingested_at ? (
            <span style={{ fontSize: "0.8rem", color: "var(--mongo-muted)" }}>
              Ingested {new Date(deal.ingested_at).toLocaleString()}
            </span>
          ) : null}
        </div>
      </header>

      {deal.status === "PENDING_ACTIVATION" && isEscrowBank ? (
        <section className="card sub-account-setup-card" aria-labelledby="sub-acct-setup-heading">
          <h2 id="sub-acct-setup-heading" className="card__title">
            Sub-Account Setup
          </h2>
          <p className="card__lead sub-account-setup-lead">
            Set each sub-account required balance before going live. Master and Distribution are fixed at ₹0 and are
            not listed here. After you click <strong>Save required balances</strong>, the <strong>Go Live</strong> button
            appears below.
          </p>
          {!subAccountsConfigured ? (
            <form className="sub-account-setup-form" onSubmit={submitSubAccountSetup}>
              {setupErr ? <div className="alert alert--error">{setupErr}</div> : null}
              {accounts.length === 0 ? (
                <p className="sub-account-setup-loading">Loading sub-accounts…</p>
              ) : editableSubAccounts.length === 0 ? (
                <p className="alert alert--error">
                  No configurable sub-accounts found. Ensure extraction was approved and waterfall rules exist.
                </p>
              ) : (
                <>
                  <div className="sub-account-setup-table-wrap">
                    <table className="sub-account-setup-table">
                      <thead>
                        <tr>
                          <th scope="col">Account name</th>
                          <th scope="col">Account type</th>
                          <th scope="col">Required balance (INR)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {editableSubAccounts.map((a) => (
                          <tr key={a.account_id}>
                            <td className="sub-account-setup-table__name">{a.account_name || "—"}</td>
                            <td>
                              <code className="sub-account-setup-type">{a.account_type}</code>
                            </td>
                            <td>
                              <input
                                className="input-field sub-account-setup-input"
                                type="text"
                                inputMode="decimal"
                                autoComplete="off"
                                aria-label={`Required balance for ${a.account_name || a.account_type}`}
                                value={balanceDraft[a.account_id] ?? ""}
                                onChange={(ev) =>
                                  setBalanceDraft((prev) => ({ ...prev, [a.account_id]: ev.target.value }))
                                }
                                disabled={setupBusy}
                              />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <button
                    type="submit"
                    className="btn btn--primary"
                    disabled={setupBusy || editableSubAccounts.length === 0}
                  >
                    Save required balances
                  </button>
                </>
              )}
            </form>
          ) : (
            <div className="go-live-panel">
              {setupOkMsg ? <div className="alert alert--success">{setupOkMsg}</div> : null}
              {accounts.length > 0 && editableSubAccounts.length === 0 ? (
                <p className="card__lead sub-account-setup-lead">
                  No priority sub-accounts were created from the approved extraction (only master and/or distribution).
                  Click <strong>Go Live</strong> to enable deposits and waterfall; edit extraction if you expected more
                  accounts.
                </p>
              ) : (
                <p className="card__lead sub-account-setup-lead">
                  Required balances are configured. Activate the deal to register scheduled jobs and allow deposits and
                  waterfall runs.
                </p>
              )}
              {activateErr ? <div className="alert alert--error">{activateErr}</div> : null}
              <button type="button" className="btn btn--primary" disabled={activateBusy} onClick={activateDeal}>
                {activateBusy ? "Activating…" : "Go Live"}
              </button>
            </div>
          )}
        </section>
      ) : null}

      {canIngest ? (
        <section className="card" aria-labelledby="ingest-heading">
          <h2 id="ingest-heading" className="card__title">
            Contract PDF
          </h2>
          <p className="card__lead">
            Upload the escrow agreement. The pipeline extracts text, creates chunks, embeds with Voyage AI, and runs
            per-field extraction for review. Progress updates in real time while the server runs each step.
          </p>
          <div
            className={`upload-zone${drag ? " upload-zone--active" : ""}`}
            onDragEnter={(e) => {
              e.preventDefault();
              setDrag(true);
            }}
            onDragLeave={(e) => {
              e.preventDefault();
              setDrag(false);
            }}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              setDrag(false);
              const f = e.dataTransfer.files?.[0];
              onPickFile(f);
            }}
          >
            <p className="upload-zone__hint">Drag and drop a PDF here, or choose a file from your computer.</p>
            <input
              ref={inputRef}
              type="file"
              accept=".pdf,application/pdf"
              className="visually-hidden"
              onChange={(e) => onPickFile(e.target.files?.[0])}
            />
            <div className="upload-zone__actions">
              <button type="button" className="btn btn--ghost" onClick={() => inputRef.current?.click()}>
                Choose PDF
              </button>
              <button
                type="button"
                className="btn btn--primary"
                disabled={!file || uploading}
                onClick={submitIngest}
              >
                {uploading ? "Running pipeline…" : "Upload & ingest"}
              </button>
            </div>
            {file ? <p className="upload-zone__file">Selected: {file.name}</p> : null}
          </div>

          {showIngestFlow ? (
            <div className="ingest-flow" aria-live="polite">
              <h3 className="ingest-flow__title">Server pipeline (live)</h3>
              <ul className="ingest-steps" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                {INGEST_PIPELINE.map((step) => {
                  const st = ingestPhases[step.id] || { phase: "pending", message: "", meta: null };
                  const phase = st.phase || "pending";
                  const cls = `ingest-step ingest-step--${phase}`;
                  return (
                    <li key={step.id} className={cls}>
                      <span className="ingest-step__icon" aria-hidden="true">
                        {stepIcon(phase)}
                      </span>
                      <div>
                        <div className="ingest-step__label">{step.label}</div>
                        {st.message ? <div className="ingest-step__msg">{st.message}</div> : null}
                        {formatMeta(st.meta) ? <div className="ingest-step__meta">{formatMeta(st.meta)}</div> : null}
                      </div>
                    </li>
                  );
                })}
              </ul>

              {extractionRows.length > 0 ? (
                <div className="extract-q-block">
                  <h3 className="ingest-flow__title">Extraction questions (live)</h3>
                  <p className="extract-q-block__lead">
                    Each field uses vector search (chunks below), then Ollama with no HTTP timeout. Expand sections to
                    inspect chunk text, the raw model output, and the parsed value.
                  </p>
                  <ul className="extract-q-list" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                    {extractionRows.map((row) => {
                      const qPhase = row.phase || "pending";
                      return (
                        <li key={row.field} className={`extract-q-item extract-q-item--${qPhase}`}>
                          <div className="extract-q-item__head">
                            <span className="extract-q-item__idx">
                              {row.index != null && row.total != null ? `${row.index}/${row.total}` : ""}
                            </span>
                            <code className="extract-q-item__field">{row.field}</code>
                            <span
                              className={
                                qPhase === "running"
                                  ? "badge badge--pending"
                                  : qPhase === "done"
                                    ? "badge badge--active"
                                    : "badge badge--draft"
                              }
                            >
                              {qPhase === "running" ? "Running" : qPhase === "done" ? "Done" : "Pending"}
                            </span>
                            {row.confidence ? (
                              <span className={confidenceBadgeClass(row.confidence)} style={{ fontSize: "0.65rem" }}>
                                {row.confidence}
                              </span>
                            ) : null}
                          </div>
                          <p className="extract-q-item__question">{row.question}</p>
                          {row.message ? <p className="extract-q-item__status">{row.message}</p> : null}
                          {row.jsonParseError ? (
                            <p className="extract-q-item__warn">LLM output was not valid JSON after stripping fences.</p>
                          ) : null}
                          {row.chunks?.length ? (
                            <details className="extract-q-details">
                              <summary>
                                RAG chunks ({row.chunks.length}) — text sent to the model may be longer than shown here
                              </summary>
                              {row.chunks.map((ch, i) => (
                                <div key={ch.chunk_id || `c-${i}`} className="extract-q-chunk">
                                  <div className="extract-q-chunk__meta">
                                    chunk_index: {ch.chunk_index ?? "—"}
                                    {Array.isArray(ch.page_numbers) && ch.page_numbers.length ? (
                                      <>
                                        {" "}
                                        · PDF{" "}
                                        {ch.page_numbers.length === 1
                                          ? `page ${ch.page_numbers[0]}`
                                          : `pages ${ch.page_numbers.join(", ")}`}
                                      </>
                                    ) : null}{" "}
                                    · vector_score: {ch.vector_score ?? "—"}
                                  </div>
                                  <div className="extract-q-chunk__label">Retrieved chunk (embedding match)</div>
                                  <pre className="extract-q-pre">{ch.text || ""}</pre>
                                  {ch.page_full_text && String(ch.page_full_text).trim() !== String(ch.text || "").trim() ? (
                                    <>
                                      <div className="extract-q-chunk__label extract-q-chunk__label--spaced">
                                        Full PDF page text (also sent to the model)
                                      </div>
                                      <pre className="extract-q-pre">{ch.page_full_text}</pre>
                                    </>
                                  ) : null}
                                </div>
                              ))}
                            </details>
                          ) : null}
                          {row.llmRaw ? (
                            <details className="extract-q-details">
                              <summary>Raw LLM response (Ollama message.content)</summary>
                              <pre className="extract-q-pre">{row.llmRaw}</pre>
                            </details>
                          ) : null}
                          {row.phase === "done" && row.parsedValue !== undefined ? (
                            <details className="extract-q-details">
                              <summary>Parsed field value (after coercion)</summary>
                              <pre className="extract-q-pre">{formatParsedExtractionValue(row.parsedValue)}</pre>
                            </details>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ) : null}

              <h3 className="ingest-flow__title">Event log</h3>
              <div className="ingest-log" role="log" aria-label="Ingest event log">
                {ingestLog.map((row, i) => (
                  <p key={`${row.t}-${i}`} className="ingest-log__line">
                    <span className="ingest-log__ts">{row.t?.slice(11, 23) || "—"}</span>
                    <strong>{row.stage}</strong> {row.status ? `· ${row.status}` : ""}{" "}
                    {row.message ? `— ${row.message}` : ""}
                  </p>
                ))}
                <span ref={logEndRef} />
              </div>
            </div>
          ) : null}

          {uploadErr ? <div className="alert alert--error">{String(uploadErr)}</div> : null}
          {uploadMsg ? <div className="alert alert--success">{uploadMsg}</div> : null}
        </section>
      ) : (
        <section className="card">
          <h2 className="card__title">Contract PDF</h2>
          <p className="card__lead" style={{ marginBottom: 0 }}>
            PDF ingestion is only available while the deal is in <strong>DRAFT</strong>. This deal is{" "}
            <strong>{deal.status}</strong>
            {deal.contract_pdf_url ? ` — reference: ${deal.contract_pdf_url}` : ""}.
          </p>
        </section>
      )}

      <section className="card">
        <h2 className="card__title">Summary</h2>
        <div className="summary-grid">
          <div>
            <div className="summary-item__label">Deal ID</div>
            <div className="summary-item__value" style={{ fontFamily: "ui-monospace, monospace", fontSize: "0.8rem" }}>
              {deal.deal_id}
            </div>
          </div>
          <div>
            <div className="summary-item__label">Description</div>
            <div className="summary-item__value">{deal.description || "—"}</div>
          </div>
          <div>
            <div className="summary-item__label">Extraction</div>
            <div className="summary-item__value">{deal.extraction_review_status || "—"}</div>
          </div>
          <div>
            <div className="summary-item__label">Activated</div>
            <div className="summary-item__value">
              {deal.activated_at ? new Date(deal.activated_at).toLocaleString() : "—"}
            </div>
          </div>
        </div>
        {typeof localStorage !== "undefined" &&
        localStorage.getItem("user_role") === "escrow_bank" &&
        deal.extraction_draft ? (
          <p style={{ marginTop: "1rem", marginBottom: 0 }}>
            <Link to={`/deals/${dealId}/extraction`} className="btn btn--ghost">
              Review &amp; edit AI extraction
            </Link>
          </p>
        ) : null}
      </section>

      <details className="raw-json">
        <summary>Technical details (raw JSON)</summary>
        <pre>{JSON.stringify(deal, null, 2)}</pre>
      </details>
    </div>
  );
}
