import React, { useCallback, useEffect, useState } from "react";
import { api, ApiError, fetchPublicStatus } from "./api.js";
import Landing from "./Landing.jsx";
import Simulator from "./Simulator.jsx";

const STATES = [
  "detected", "contacted", "reminded", "collecting", "confirming",
  "write_pending", "uncertain", "escalated", "resolved",
  "rto_confirmed", "closed", "opted_out",
];
const TERMINAL = new Set(["resolved", "rto_confirmed", "closed", "opted_out"]);
const PAGE_SIZE = 25;

const STATE_COLOR = {
  resolved: "#10b981",
  rto_confirmed: "#6366f1",
  escalated: "#818cf8",
  write_pending: "#f59e0b",
  uncertain: "#f59e0b",
  reminded: "#eab308",
  opted_out: "#f43f5e",
  closed: "#94a3b8",
  contacted: "#38bdf8",
  collecting: "#0ea5e9",
  confirming: "#06b6d4",
  detected: "#64748b",
};

function fmtDuration(sec) {
  if (sec === null || sec === undefined) return "—";
  if (sec < 60) return `${Math.round(sec)}s`;
  if (sec < 3600) return `${Math.round(sec / 60)}m`;
  return `${(sec / 3600).toFixed(1)}h`;
}

function LogoMark() {
  return (
    <svg width="28" height="28" viewBox="0 0 64 64" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id="lg" x1="0" y1="0" x2="64" y2="64" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#10b981" />
          <stop offset="55%" stopColor="#06b6d4" />
          <stop offset="100%" stopColor="#6366f1" />
        </linearGradient>
      </defs>
      <rect x="4" y="4" width="56" height="56" rx="16" fill="#0b1220" />
      <rect x="5" y="5" width="54" height="54" rx="15" stroke="url(#lg)" strokeWidth="2.5" />
      <path d="M18 39L32 16L46 39L32 33L18 39Z" fill="url(#lg)" />
      <circle cx="32" cy="43" r="3.5" fill="#10b981" />
    </svg>
  );
}

export default function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem("ndr-theme") || "dark");
  const [me, setMe] = useState(undefined);
  const [view, setView] = useState("landing"); // landing | sim | console | login
  const [caseId, setCaseId] = useState(null);
  const [status, setStatus] = useState(null);
  const [toast, setToast] = useState(null);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("ndr-theme", theme);
  }, [theme]);

  useEffect(() => {
    fetchPublicStatus().then(setStatus).catch(() => setStatus(null));
    api("/me")
      .then((u) => {
        setMe(u);
        setView("console");
      })
      .catch(() => setMe(null));
  }, []);

  const notify = useCallback((msg, kind = "ok") => {
    setToast({ msg, kind });
    setTimeout(() => setToast((t) => (t?.msg === msg ? null : t)), 3200);
  }, []);

  const signOut = async () => {
    await api("/logout", { method: "POST" }).catch(() => {});
    setMe(null);
    setCaseId(null);
    setView("landing");
    notify("Signed out", "ok");
  };

  const openConsole = () => {
    if (me) {
      setCaseId(null);
      setView("console");
    } else {
      setView("login");
    }
  };

  return (
    <div className="shell">
      <div className="ambient-bg" aria-hidden="true">
        <div className="ambient-orb orb-1" />
        <div className="ambient-orb orb-2" />
        <div className="ambient-orb orb-3" />
      </div>

      <header className="topbar">
        <div className="topbar-inner">
          <button className="brand" onClick={() => { setCaseId(null); setView(me ? "console" : "landing"); }}>
            <LogoMark />
            <span>NDR Rescue</span>
            <span className="brand-sub">FDE</span>
          </button>

          <nav className="nav-links" aria-label="Primary">
            <button className={`nav-btn ${view === "landing" ? "active" : ""}`} onClick={() => setView("landing")}>
              Overview
            </button>
            <button className={`nav-btn ${view === "sim" ? "active" : ""}`} onClick={() => setView("sim")}>
              Live Simulator
            </button>
            <button className={`nav-btn ${view === "console" || view === "login" ? "active" : ""}`} onClick={openConsole}>
              cases
            </button>
          </nav>

          <span className="grow" />

          {status?.ok && (
            <span className="live-pill" title={`Worker: ${status.worker_mode}`}>
              <span className="live-dot" />
              Live
            </span>
          )}

          <button
            className="btn btn-icon"
            onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
            aria-label="Toggle color theme"
            title="Toggle light/dark theme"
          >
            {theme === "dark" ? "☀" : "☾"}
          </button>

          {me ? (
            <button className="btn btn-sm" onClick={signOut}>sign out</button>
          ) : (
            <button className="btn btn-primary btn-sm" onClick={openConsole}>Ops Sign In</button>
          )}
        </div>
      </header>

      <main style={{ flex: 1 }}>
        {me === undefined ? (
          <div className="dash-pad"><div className="skel" style={{ height: 48, marginBottom: 16 }} /><div className="skel" style={{ height: 220 }} /></div>
        ) : view === "landing" ? (
          <Landing status={status} onOpenSimulator={() => setView("sim")} onOpenConsole={openConsole} />
        ) : view === "sim" ? (
          <Simulator onNotify={notify} />
        ) : view === "login" || !me ? (
          <Login
            onDone={() =>
              api("/me").then((u) => {
                setMe(u);
                setView("console");
                notify("Signed in to Ops Console", "ok");
              })
            }
          />
        ) : caseId ? (
          <CaseView
            id={caseId}
            onBack={() => setCaseId(null)}
            onAuthLost={() => { setMe(null); setView("login"); }}
            onNotify={notify}
          />
        ) : (
          <CaseList
            onOpen={setCaseId}
            onAuthLost={() => { setMe(null); setView("login"); }}
          />
        )}
      </main>

      <footer className="footer">
        <div className="container" style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}>
          <span>Dellivery NDR Rescue · India AI Open Round 2 (Forward Deployed Engineer)</span>
          <span className="mono">
            Postgres 16 · FastAPI · React 18 · AES-256-GCM · Idempotent TMS
          </span>
        </div>
      </footer>

      {toast && (
        <div className={`toast ${toast.kind}`} role="status">
          {toast.msg}
        </div>
      )}
    </div>
  );
}

function Login({ onDone }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await api("/login", { method: "POST", body: { email, password } });
      onDone();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="container">
      <div className="card login-wrap">
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 14 }}>
          <LogoMark />
          <h1>Ops Console</h1>
        </div>
        <p>Sign in with your operator account. Protected by Argon2id and lockout throttling.</p>
        <form className="login-form" onSubmit={submit}>
          <label className="field">
            email
            <input
              className="input"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="username"
              placeholder="ops@dellivery.example"
              required
            />
          </label>
          <label className="field">
            password
            <input
              className="input"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              placeholder="••••••••••"
              required
            />
          </label>
          {error && <div role="alert" className="alert-err">{error}</div>}
          <button className="btn btn-primary" type="submit" disabled={busy}>
            {busy ? "Signing in…" : "sign in"}
          </button>
        </form>
      </div>
    </div>
  );
}

function useGuard(onAuthLost) {
  return useCallback(
    (err) => {
      if (err instanceof ApiError && err.status === 401) onAuthLost();
    },
    [onAuthLost]
  );
}

function CaseList({ onOpen, onAuthLost }) {
  const [state, setState] = useState("");
  const [awb, setAwb] = useState("");
  const [review, setReview] = useState(false);
  const [offset, setOffset] = useState(0);
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [loading, setLoading] = useState(true);
  const [rows, setRows] = useState([]);
  const [metrics, setMetrics] = useState(null);
  const [error, setError] = useState("");
  const guard = useGuard(onAuthLost);

  const load = useCallback(() => {
    const q = new URLSearchParams();
    if (state) q.set("state", state);
    if (awb) q.set("awb", awb);
    if (review) q.set("needs_review", "true");
    q.set("limit", String(PAGE_SIZE));
    q.set("offset", String(offset));
    return Promise.all([
      api(`/cases?${q}`).then((d) => { setRows(d.cases); setError(""); }),
      api("/metrics").then(setMetrics),
    ])
      .catch((e) => { guard(e); setError(e.message); })
      .finally(() => setLoading(false));
  }, [state, awb, review, offset, guard]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!autoRefresh) return undefined;
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [autoRefresh, load]);

  return (
    <section className="dash-pad">
      {metrics ? <Metrics m={metrics} onPickState={(s) => { setOffset(0); setState(s === state ? "" : s); }} /> : (
        <div className="metrics-grid">
          {[1, 2, 3, 4, 5, 6].map((i) => <div key={i} className="card metric-card"><div className="skel" style={{ height: 30, marginBottom: 6 }} /><div className="skel" style={{ width: "70%" }} /></div>)}
        </div>
      )}

      <div className="card toolbar">
        <label className="field">
          state
          <select className="select" value={state} onChange={(e) => { setOffset(0); setState(e.target.value); }}>
            <option value="">all</option>
            {STATES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <label className="field" style={{ flex: 1, minWidth: 160 }}>
          awb
          <input
            className="input mono"
            value={awb}
            onChange={(e) => { setOffset(0); setAwb(e.target.value); }}
            placeholder="starts with"
          />
        </label>
        <label className="check-label">
          <input type="checkbox" checked={review} onChange={(e) => { setOffset(0); setReview(e.target.checked); }} />
          needs a person
        </label>
        <label className="check-label">
          <input type="checkbox" checked={autoRefresh} onChange={(e) => setAutoRefresh(e.target.checked)} />
          auto-refresh 10s
        </label>
        <button className="btn btn-sm" onClick={load}>↻ Refresh</button>
      </div>

      {error && <div role="alert" className="alert-err" style={{ marginBottom: 12 }}>{error}</div>}

      <div className="card table-card">
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>awb</th>
                <th>state</th>
                <th>reason</th>
                <th>lang</th>
                <th>last write</th>
                <th>updated</th>
              </tr>
            </thead>
            <tbody>
              {loading && rows.length === 0 ? (
                [1, 2, 3, 4].map((n) => (
                  <tr key={n}>
                    <td colSpan="6"><div className="skel" style={{ height: 20 }} /></td>
                  </tr>
                ))
              ) : (
                rows.map((r) => (
                  <tr
                    key={r.id}
                    tabIndex={0}
                    onClick={() => onOpen(r.id)}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onOpen(r.id); } }}
                  >
                    <td className="mono" style={{ fontWeight: 600 }}>
                      {r.awb}
                      {r.opted_out && <span className="tag-stop">stopped</span>}
                    </td>
                    <td><span className={`pill pill-${r.state}`}>{r.state}</span></td>
                    <td className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>{r.reason_code}</td>
                    <td>{r.language || "—"}</td>
                    <td>{r.last_intent_status ? <span className={`pill pill-${r.last_intent_status}`}>{r.last_intent_status}</span> : "—"}</td>
                    <td className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {new Date(r.updated_at).toLocaleString()}
                    </td>
                  </tr>
                ))
              )}
              {!loading && rows.length === 0 && (
                <tr><td colSpan="6" style={{ textAlign: "center", padding: 32, color: "var(--text-dim)" }}>No matching cases found.</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="pagination">
          <span>Showing {rows.length} cases (offset {offset})</span>
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn btn-sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
              ← Prev
            </button>
            <button className="btn btn-sm" disabled={rows.length < PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>
              Next →
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}

function Metrics({ m, onPickState }) {
  const i = m.intents || {};
  const s = m.summary || {};
  const total = Object.values(m.cases_by_state || {}).reduce((a, b) => a + b, 0);
  const rescuedPct = s.rescued_pct ?? (total ? ((100 * (i.rescued || 0)) / total).toFixed(1) : "0.0");

  const cells = [
    ["cases", total, ""],
    ["contacted", s.contacted ?? total, "accent-cyan"],
    ["verified rescues", i.rescued ?? 0, "accent-emerald"],
    ["rescued %", `${rescuedPct}%`, "accent-emerald"],
    ["median resolve", fmtDuration(s.median_resolve_seconds), "accent-cyan"],
    ["return confirmed", i.rto_confirmed ?? 0, "accent-indigo"],
    ["resolved by a person", i.operator_resolved ?? 0, "accent-indigo"],
    ["waiting on the tms", i.unconfirmed ?? 0, "accent-amber"],
    ["needs review", i.needs_review ?? 0, i.needs_review > 0 ? "accent-amber" : ""],
    ["write refused", i.failed ?? 0, i.failed > 0 ? "accent-rose" : ""],
  ];

  const entries = Object.entries(m.cases_by_state || {}).sort((a, b) => b[1] - a[1]);

  return (
    <div>
      <div className="metrics metrics-grid">
        {cells.map(([k, v, cls]) => (
          <div key={k} className={`card metric-card ${cls}`}>
            <b>{v}</b>
            <span>{k}</span>
          </div>
        ))}
      </div>
      {total > 0 && (
        <div className="card dist-bar-wrap">
          <div className="dist-bar">
            {entries.map(([st, count]) => (
              <button
                key={st}
                className="dist-seg"
                title={`${st}: ${count} (click to filter)`}
                style={{ width: `${(100 * count) / total}%`, background: STATE_COLOR[st] || "#64748b" }}
                onClick={() => onPickState(st)}
              />
            ))}
          </div>
          <div className="dist-legend">
            {entries.map(([st, count]) => (
              <span key={st} style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer" }} onClick={() => onPickState(st)}>
                <i style={{ width: 8, height: 8, borderRadius: 99, background: STATE_COLOR[st] || "#64748b", display: "inline-block" }} />
                {st}: <strong className="mono">{count}</strong>
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function CaseView({ id, onBack, onAuthLost, onNotify }) {
  const [d, setD] = useState(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(null); // { title, body, action }
  const guard = useGuard(onAuthLost);

  const load = useCallback(
    () =>
      api(`/cases/${id}`)
        .then((res) => { setD(res); setError(""); })
        .catch((e) => { guard(e); setError(e.message); }),
    [id, guard]
  );

  useEffect(() => { load(); }, [load]);

  const act = async (path, body, okMsg) => {
    setError("");
    setBusy(true);
    try {
      await api(path, { method: "POST", body });
      await load();
      if (okMsg) onNotify?.(okMsg, "ok");
    } catch (e) {
      guard(e);
      setError(e.message);
      onNotify?.(e.message, "err");
    } finally {
      setBusy(false);
    }
  };

  if (!d) {
    return (
      <section className="dash-pad">
        <button className="btn btn-sm" onClick={onBack}>← back</button>
        {error ? <div className="alert-err" style={{ marginTop: 14 }}>{error}</div> : (
          <div style={{ marginTop: 16 }}>
            <div className="skel" style={{ height: 36, width: "40%", marginBottom: 14 }} />
            <div className="cols">
              <div className="card panel"><div className="skel" style={{ height: 260 }} /></div>
              <div className="card panel"><div className="skel" style={{ height: 260 }} /></div>
            </div>
          </div>
        )}
      </section>
    );
  }

  const c = d.case;
  const review = d.intents.filter((i) => i.status === "needs_review");
  const isTerminal = TERMINAL.has(c.state);

  return (
    <section className="dash-pad">
      <button className="btn btn-sm" onClick={onBack}>← back to cases</button>

      <div className="case-head">
        <div>
          <div className="case-title">
            <h2 className="mono">{c.awb}</h2>
            <span className={`pill pill-${c.state}`}>{c.state}</span>
            {c.opted_out && <span className="tag-stop">customer stopped</span>}
          </div>
          <p className="dim" style={{ margin: "6px 0 0", fontSize: 13 }}>
            {c.brand || "Dellivery"} · <span className="mono">{c.reason_code}</span> · {c.language || "language unknown"}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button
            className="btn btn-indigo btn-sm"
            disabled={busy || c.state === "escalated" || isTerminal}
            onClick={() => act(`/cases/${id}/takeover`, undefined, "Case taken over")}
          >
            take over
          </button>
          <button
            className="btn btn-danger btn-sm"
            disabled={busy || isTerminal}
            onClick={() =>
              setConfirm({
                title: "Close this case?",
                body: `Case ${c.awb} will be moved to closed with no further automated follow-up.`,
                run: () => act(`/cases/${id}/close`, undefined, "Case closed"),
              })
            }
          >
            close case
          </button>
          <button className="btn btn-sm" onClick={load} disabled={busy}>↻</button>
        </div>
      </div>

      {error && <div role="alert" className="alert-err" style={{ marginBottom: 14 }}>{error}</div>}

      {review.map((i) => (
        <div key={i.id} className="review-banner">
          <div>
            <strong>{i.kind}</strong> could not be verified ({i.review_reason || "unknown reason"}). Check the courier, then decide:
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button
              className="btn btn-emerald btn-sm"
              disabled={busy}
              onClick={() =>
                setConfirm({
                  title: "Confirm write happened?",
                  body: `Marks ${i.kind} as confirmed (operator). Counted separately from verified read-back rescues.`,
                  run: () => act(`/intents/${i.id}/resolve`, { outcome: "confirmed" }, "Marked confirmed by operator"),
                })
              }
            >
              it happened
            </button>
            <button
              className="btn btn-danger btn-sm"
              disabled={busy}
              onClick={() =>
                setConfirm({
                  title: "Confirm write did NOT happen?",
                  body: `Marks ${i.kind} as failed (operator).`,
                  run: () => act(`/intents/${i.id}/resolve`, { outcome: "failed" }, "Marked failed by operator"),
                })
              }
            >
              it did not
            </button>
          </div>
        </div>
      ))}

      <div className="cols">
        <div className="card panel">
          <h3>conversation</h3>
          <div className="wa-frame">
            <ul className="wa-messages">
              {d.messages.map((m) => (
                <li key={m.seq} className={`wa-bubble ${m.direction}`}>
                  <div className="wa-meta">
                    <span>{m.author}</span>
                    {m.direction === "outbound" && !m.released && (
                      <span style={{ color: "var(--amber)" }}>
                        {m.withheld ? "withheld" : "not yet shown"}
                      </span>
                    )}
                  </div>
                  <div>{m.purged ? <em>text removed (retention)</em> : m.text}</div>
                </li>
              ))}
              {d.messages.length === 0 && <li style={{ color: "var(--text-dim)", margin: "auto" }}>No messages yet.</li>}
            </ul>
            {c.state === "escalated" && !c.opted_out && (
              <form
                className="wa-compose"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (text.trim()) {
                    act(`/cases/${id}/message`, { text: text.trim() }, "Message queued via release door");
                    setText("");
                  }
                }}
              >
                <input
                  className="input"
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="message to the customer"
                  maxLength={1000}
                />
                <button className="btn btn-primary btn-sm" type="submit" disabled={busy || !text.trim()}>
                  send
                </button>
              </form>
            )}
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card panel">
            <h3>writes &amp; intents</h3>
            {d.intents.length === 0 ? (
              <p className="dim" style={{ margin: 0, fontSize: 13 }}>No TMS writes attempted yet.</p>
            ) : (
              <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "flex", flexDirection: "column", gap: 8 }}>
                {d.intents.map((i) => (
                  <li key={i.id} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "9px 12px", borderRadius: 10, background: "var(--bg-hover)" }}>
                    <div>
                      <strong className="mono" style={{ fontSize: 12.5 }}>{i.kind}</strong>
                      <div className="mono dim" style={{ fontSize: 10.5 }}>{i.id.slice(0, 12)}…</div>
                    </div>
                    <span className={`pill pill-${i.status}`}>
                      {i.status}{i.confirmed_via ? ` (${i.confirmed_via})` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="card panel">
            <h3>immutable timeline</h3>
            <ul className="timeline">
              {d.timeline.map((e, n) => (
                <li key={n} className={`tl-item actor-${e.actor}`}>
                  <div className="tl-head">
                    <span className="mono dim" style={{ fontSize: 11 }}>{new Date(e.at).toLocaleTimeString()}</span>
                    <strong>{e.kind}</strong>
                    <span className="pill pill-detected" style={{ fontSize: 10 }}>{e.actor}</span>
                  </div>
                  <div className="tl-data">
                    {Object.entries(e.data || {})
                      .map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`)
                      .join("  ")}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>

      {confirm && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" onClick={() => setConfirm(null)}>
          <div className="card modal" onClick={(e) => e.stopPropagation()}>
            <h3>{confirm.title}</h3>
            <p>{confirm.body}</p>
            <div className="modal-actions">
              <button className="btn btn-sm" onClick={() => setConfirm(null)}>Cancel</button>
              <button
                className="btn btn-primary btn-sm"
                onClick={async () => {
                  const fn = confirm.run;
                  setConfirm(null);
                  await fn();
                }}
              >
                Confirm
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
