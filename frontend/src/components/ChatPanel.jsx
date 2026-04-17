import { useState } from "react";

export default function ChatPanel({ dealId }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [sources, setSources] = useState(null);

  const sendMessage = async () => {
    setAnswer("");
    setSources(null);
    const token = localStorage.getItem("access_token");
    const response = await fetch(`/api/deals/${dealId}/chat`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ question }),
    });

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let acc = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      const chunk = decoder.decode(value, { stream: true });
      for (const line of chunk.split("\n")) {
        if (line.startsWith("data: ")) {
          const tokenLine = line.slice(6);
          if (tokenLine === "[DONE]") return;
          if (tokenLine.startsWith("[SOURCES]")) {
            try {
              const json = JSON.parse(tokenLine.slice("[SOURCES]".length));
              setSources(json);
            } catch {
              setSources(null);
            }
            continue;
          }
          acc += tokenLine;
          setAnswer(acc);
        }
      }
    }
  };

  return (
    <section className="card" style={{ marginBottom: 0 }}>
      <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
        <textarea
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          rows={3}
          placeholder="Ask about the contract…"
          className="input-field"
          style={{ marginBottom: 0, minHeight: "5rem", resize: "vertical" }}
        />
        <button type="button" className="btn btn--primary" onClick={sendMessage} style={{ alignSelf: "flex-start" }}>
          Send
        </button>
        <div
          style={{
            minHeight: 120,
            padding: "1rem",
            background: "var(--mongo-surface)",
            borderRadius: "var(--mongo-radius-sm)",
            border: "1px solid var(--mongo-tint)",
            whiteSpace: "pre-wrap",
            fontSize: "0.9rem",
          }}
        >
          {answer || <span style={{ color: "var(--mongo-muted)" }}>Answer appears here.</span>}
        </div>
        {sources?.chunks?.length ? (
          <div>
            <h4 className="card__title" style={{ marginBottom: "0.5rem" }}>
              Sources
            </h4>
            <ul className="data-rows">
              {sources.chunks.map((c, i) => (
                <li key={i} style={{ fontSize: "0.85rem" }}>
                  <div style={{ color: "var(--mongo-muted)", marginBottom: 4 }}>
                    chunk #{c.chunk_index} — vector: {c.vector_score ?? "—"} rerank: {c.rerank_score ?? "—"}
                  </div>
                  <div style={{ color: "var(--mongo-text)" }}>{c.text}</div>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    </section>
  );
}
