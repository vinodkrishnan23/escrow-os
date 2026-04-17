/**
 * Field metadata for extraction review UI (spec.md §1067–1071).
 * Keep paths/required/kind aligned with backend `EXTRACTION_QUERIES` in
 * `services/extraction_service.py`.
 */
export const EXTRACTION_FIELD_SPECS = [
  { path: "parties.concessionaire.name", label: "Concessionaire — legal name", required: true, kind: "string" },
  {
    path: "parties.concessionaire.registered_address",
    label: "Concessionaire — registered address",
    required: true,
    kind: "string",
  },
  { path: "parties.lenders_representative.name", label: "Lenders' representative — name", required: true, kind: "string" },
  {
    path: "parties.lenders_representative.registered_address",
    label: "Lenders' representative — address",
    required: false,
    kind: "string",
  },
  { path: "parties.escrow_bank.name", label: "Escrow bank — legal name", required: true, kind: "string" },
  { path: "parties.escrow_bank.registered_address", label: "Escrow bank — registered address", required: true, kind: "string" },
  { path: "parties.authority.name", label: "Authority — legal name", required: true, kind: "string" },
  { path: "parties.authority.registered_address", label: "Authority — registered address", required: false, kind: "string" },
  { path: "key_dates.execution_date", label: "Execution date", required: true, kind: "date" },
  { path: "key_dates.concession_agreement_date", label: "Concession agreement date", required: true, kind: "date" },
  { path: "project.name", label: "Project name", required: true, kind: "string" },
  { path: "project.total_project_cost", label: "Total project cost", required: false, kind: "number" },
  { path: "cure_periods.payment_default_days", label: "Cure period — payment default (days)", required: true, kind: "integer" },
  { path: "cure_periods.general_default_days", label: "Cure period — general default (days)", required: false, kind: "integer" },
  {
    path: "notification_rules.balance_alert_days_before_payment",
    label: "Balance alert (days before payment)",
    required: false,
    kind: "integer",
  },
];

export const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

export function getNested(obj, path) {
  if (!obj || typeof obj !== "object") return undefined;
  const keys = path.split(".");
  let cur = obj;
  for (const k of keys) {
    if (cur == null || typeof cur !== "object") return undefined;
    cur = cur[k];
  }
  return cur;
}

export function setNested(obj, path, value) {
  const keys = path.split(".");
  const last = keys.pop();
  let cur = obj;
  for (const k of keys) {
    if (cur[k] == null || typeof cur[k] !== "object") cur[k] = {};
    cur = cur[k];
  }
  cur[last] = value;
}

function isEmptyScalar(v) {
  return v == null || (typeof v === "string" && !v.trim());
}

function waterfallOk(draft) {
  const rules = draft?.waterfall_rules;
  if (!Array.isArray(rules) || rules.length === 0) return false;
  return rules.every((r) => r && typeof r === "object" && String(r.description || "").trim());
}

/** CSS modifier: blocking | optional | optional-warn | '' */
export function fieldTone(spec, draft) {
  if (spec.path === "waterfall_rules") {
    if (spec.required && !waterfallOk(draft)) return "blocking";
    return "";
  }
  const v = getNested(draft, spec.path);
  const empty = isEmptyScalar(v);
  if (spec.required) {
    if (empty) return "blocking";
    if (spec.kind === "date" && !ISO_DATE.test(String(v).trim().slice(0, 10))) return "blocking";
    if (spec.kind === "integer") {
      if (typeof v === "boolean") return "blocking";
      if (typeof v === "number" && Number.isFinite(v)) return "";
      if (typeof v === "string" && v.trim() && /^-?\d+$/.test(v.trim())) return "";
      return "blocking";
    }
    return "";
  }
  if (empty) return "optional";
  if (spec.kind === "date" && !ISO_DATE.test(String(v).trim().slice(0, 10))) return "optional-warn";
  if (spec.kind === "integer") {
    if (typeof v === "boolean") return "optional-warn";
    if (typeof v === "number" && Number.isFinite(v)) return "";
    if (typeof v === "string" && /^-?\d+$/.test(v.trim())) return "";
    return "optional-warn";
  }
  if (spec.kind === "number") {
    const n = parseFloat(String(v).replace(/,/g, ""));
    if (Number.isFinite(n)) return "";
    return "optional-warn";
  }
  return "";
}

export function waterfallTone(draft) {
  const spec = { path: "waterfall_rules", required: true };
  return fieldTone(spec, draft);
}
