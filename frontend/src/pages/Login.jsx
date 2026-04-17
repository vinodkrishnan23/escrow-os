import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { formatApiDetail } from "../utils/apiDetail.js";

export default function Login() {
  const [email, setEmail] = useState("escrow@escrowos.local");
  const [password, setPassword] = useState("escrow_dev");
  const [err, setErr] = useState("");
  const nav = useNavigate();

  const submit = async (e) => {
    e.preventDefault();
    setErr("");
    const r = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      setErr(formatApiDetail(j.detail) || "Login failed");
      return;
    }
    const data = await r.json();
    localStorage.setItem("access_token", data.access_token);
    if (data.role != null) localStorage.setItem("user_role", data.role);
    else localStorage.removeItem("user_role");
    window.dispatchEvent(new Event("escrow-auth"));
    nav("/deals");
  };

  return (
    <div className="login-panel">
      <h1 className="page-head__title" style={{ marginBottom: "0.5rem" }}>
        Sign in
      </h1>
      <p style={{ color: "var(--mongo-muted)", fontSize: "0.9rem", marginBottom: "1.25rem" }}>
        Escrow bank console — MVP demo
      </p>
      <form onSubmit={submit}>
        <label className="summary-item__label" htmlFor="email">
          Email
        </label>
        <input
          id="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          type="text"
          autoComplete="username"
          className="input-field"
        />
        <label className="summary-item__label" htmlFor="password">
          Password
        </label>
        <input
          id="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          type="password"
          autoComplete="current-password"
          className="input-field"
        />
        {err ? <div className="alert alert--error">{err}</div> : null}
        <button type="submit" className="btn btn--primary" style={{ width: "100%", marginTop: "0.5rem" }}>
          Continue
        </button>
      </form>
      <p style={{ color: "var(--mongo-muted)", fontSize: "0.8rem", marginTop: "1.25rem", marginBottom: 0 }}>
        Default: escrow@escrowos.local / escrow_dev
      </p>
    </div>
  );
}
