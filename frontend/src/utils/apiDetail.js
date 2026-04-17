/** Turn FastAPI `detail` (string | object | array) into a single display string. */
export function formatApiDetail(detail) {
  if (detail == null || detail === "") return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((x) => {
        if (typeof x === "string") return x;
        if (x && typeof x === "object" && "msg" in x) return String(x.msg);
        try {
          return JSON.stringify(x);
        } catch {
          return String(x);
        }
      })
      .join("; ");
  }
  if (typeof detail === "object" && detail !== null && "msg" in detail) {
    return String(detail.msg);
  }
  try {
    return JSON.stringify(detail);
  } catch {
    return String(detail);
  }
}
