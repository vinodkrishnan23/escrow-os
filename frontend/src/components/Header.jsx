import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { formatDateTime } from "../utils/format.js";

const NOTIF_ICONS = {
  NEW_WITHDRAWAL_REQUEST: "📋",
  REQUEST_APPROVED: "✅",
  REQUEST_REJECTED: "❌",
  REQUEST_READY_FOR_EXECUTION: "🔔",
  PAYMENT_EXECUTED: "💰",
  DEAL_LIVE: "🟢",
};

function dispatchRequestsRefresh(dealId) {
  if (dealId) {
    window.dispatchEvent(new CustomEvent("escrow-requests-refresh", { detail: { dealId } }));
  }
}

export default function Header() {
  const nav = useNavigate();
  const [token, setToken] = useState(() =>
    typeof localStorage !== "undefined" ? localStorage.getItem("access_token") : null,
  );
  const [notifications, setNotifications] = useState([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [open, setOpen] = useState(false);
  const wrapRef = useRef(null);

  const logout = () => {
    localStorage.removeItem("access_token");
    localStorage.removeItem("user_role");
    setToken(null);
    nav("/login");
  };

  useEffect(() => {
    const onStorage = () => {
      setToken(localStorage.getItem("access_token"));
    };
    window.addEventListener("storage", onStorage);
    window.addEventListener("escrow-auth", onStorage);
    return () => {
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("escrow-auth", onStorage);
    };
  }, []);

  useEffect(() => {
    if (!token) {
      setNotifications([]);
      setUnreadCount(0);
      return;
    }
    const url = `/api/notifications/stream?access_token=${encodeURIComponent(token)}`;
    const es = new EventSource(url);
    es.onmessage = (e) => {
      let n;
      try {
        n = JSON.parse(e.data);
      } catch {
        return;
      }
      if (n.type === "HEARTBEAT") return;
      const localId = crypto.randomUUID();
      const received_at = new Date().toISOString();
      setNotifications((prev) => [{ ...n, _localId: localId, received_at, read: false }, ...prev].slice(0, 20));
      setUnreadCount((prev) => prev + 1);
      dispatchRequestsRefresh(n.deal_id);
    };
    es.onerror = () => {
      es.close();
    };
    return () => {
      es.close();
    };
  }, [token]);

  useEffect(() => {
    if (!open) return;
    const close = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const toggleBell = () => {
    setOpen((v) => {
      const next = !v;
      if (next) {
        setNotifications((prev) => prev.map((x) => ({ ...x, read: true })));
        setUnreadCount(0);
      }
      return next;
    });
  };

  const onItemClick = (n) => {
    setOpen(false);
    if (n.deal_id) {
      nav(`/deals/${n.deal_id}/requests`);
    }
  };

  const shown = notifications.slice(0, 20);

  return (
    <header className="app-header">
      <Link to="/deals" className="app-header__brand">
        EscrowOS
      </Link>
      <div className="app-header__right">
        {token ? (
          <>
            <div className="notif-bell-wrap" ref={wrapRef}>
              <button
                type="button"
                className="notif-bell-btn"
                aria-label="Notifications"
                aria-expanded={open}
                onClick={toggleBell}
              >
                <span className="notif-bell-icon" aria-hidden>
                  🔔
                </span>
                {unreadCount > 0 ? (
                  <span className="notif-bell-badge">{unreadCount > 99 ? "99+" : unreadCount}</span>
                ) : null}
              </button>
              {open ? (
                <div className="notif-dropdown notif-dropdown--phase5" role="menu">
                  {shown.length === 0 ? (
                    <p className="notif-dropdown__empty">No notifications yet.</p>
                  ) : (
                    <ul className="notif-dropdown__list notif-dropdown__list--phase5">
                      {shown.map((n) => (
                        <li
                          key={n._localId}
                          className={!n.read ? "notif-dropdown__row notif-dropdown__row--unread" : "notif-dropdown__row"}
                        >
                          <button type="button" className="notif-dropdown__item notif-dropdown__item--phase5" onClick={() => onItemClick(n)}>
                            <span className="notif-dropdown__icon" aria-hidden>
                              {NOTIF_ICONS[n.type] || "📌"}
                            </span>
                            <span className="notif-dropdown__body">
                              <span className="notif-dropdown__msg notif-dropdown__msg--phase5">{n.message}</span>
                              <span className="notif-dropdown__time notif-dropdown__time--phase5">
                                {formatDateTime(n.received_at)}
                              </span>
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ) : null}
            </div>
            <button type="button" className="btn btn--primary" onClick={logout}>
              Log out
            </button>
          </>
        ) : null}
      </div>
    </header>
  );
}
