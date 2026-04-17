import { useCallback, useEffect, useState } from "react";
import { NavLink } from "react-router-dom";

const auth = () => ({ Authorization: `Bearer ${localStorage.getItem("access_token")}` });

export default function DealSubnav({ dealId }) {
  const cls = ({ isActive }) => (isActive ? "deal-nav-link deal-nav-link--active" : "deal-nav-link");
  const base = `/deals/${dealId}`;
  const role = typeof localStorage !== "undefined" ? localStorage.getItem("user_role") : null;
  const [badgeCount, setBadgeCount] = useState(null);

  const loadBadge = useCallback(async () => {
    if (!dealId || !localStorage.getItem("access_token")) {
      setBadgeCount(null);
      return;
    }
    if (role === "authority" || !role) {
      setBadgeCount(null);
      return;
    }
    const r = await fetch(`/api/deals/${dealId}/requests`, { headers: auth() });
    if (!r.ok) {
      setBadgeCount(null);
      return;
    }
    const rows = await r.json();
    let n = 0;
    if (role === "concessionaire") {
      n = rows.filter((x) => x.status === "SUBMITTED").length;
    } else if (role === "lenders_rep") {
      n = rows.length;
    } else if (role === "escrow_bank") {
      n = rows.length;
    }
    setBadgeCount(n);
  }, [dealId, role]);

  useEffect(() => {
    loadBadge();
  }, [loadBadge]);

  useEffect(() => {
    const onRefresh = (e) => {
      if (e.detail?.dealId === dealId) loadBadge();
    };
    window.addEventListener("escrow-requests-refresh", onRefresh);
    return () => window.removeEventListener("escrow-requests-refresh", onRefresh);
  }, [dealId, loadBadge]);

  const requestsBadge =
    role !== "authority" && badgeCount != null && badgeCount > 0 ? (
      <span className="deal-nav-badge">{badgeCount > 99 ? "99+" : badgeCount}</span>
    ) : null;

  return (
    <nav className="deal-nav" aria-label="Deal sections">
      <NavLink to={`${base}/overview`} end className={cls}>
        Overview
      </NavLink>
      {role === "escrow_bank" ? (
        <NavLink to={`${base}/extraction`} className={cls}>
          Extraction review
        </NavLink>
      ) : null}
      <NavLink to={`${base}/accounts`} className={cls}>
        Accounts
      </NavLink>
      <NavLink to={`${base}/requests`} className={cls}>
        <span className="deal-nav-link__label">
          Requests
          {requestsBadge}
        </span>
      </NavLink>
      <NavLink to={`${base}/compliance`} className={cls}>
        Compliance
      </NavLink>
      <NavLink to={`${base}/chat`} className={cls}>
        Chat
      </NavLink>
      <NavLink to={`${base}/audit`} className={cls}>
        Audit
      </NavLink>
    </nav>
  );
}
