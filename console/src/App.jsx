import React, { useCallback, useEffect, useState } from "react";
import { api, ApiError, fetchPublicStatus } from "./api.js";
import AboutPage from "./AboutPage.jsx";
import ApiDocsPage from "./ApiDocsPage.jsx";
import ArchPage from "./ArchPage.jsx";
import EvalLab from "./EvalLab.jsx";
import Landing from "./Landing.jsx";
import NotFound from "./NotFound.jsx";
import SafetyPage from "./SafetyPage.jsx";
import SandboxPage from "./SandboxPage.jsx";
import Simulator from "./Simulator.jsx";

const HASH_TO_VIEW = {
  "": "landing",
  "/": "landing",
  "/simulator": "sim",
  "/sandbox": "sandbox",
  "/eval": "eval",
  "/architecture": "arch",
  "/safety": "safety",
  "/api": "api",
  "/about": "about",
  "/console": "console",
  "/login": "login",
};
const VIEW_TO_HASH = {
  landing: "#/",
  sim: "#/simulator",
  sandbox: "#/sandbox",
  eval: "#/eval",
  arch: "#/architecture",
  safety: "#/safety",
  api: "#/api",
  about: "#/about",
  console: "#/console",
  login: "#/login",
};

function readViewFromHash() {
  const raw = (window.location.hash || "").replace(/^#/, "");
  if (raw in HASH_TO_VIEW) return HASH_TO_VIEW[raw];
  return "notfound";
}

const STATES = [
  "detected", "contacted", "reminded", "collecting", "confirming",
  "write_pending", "uncertain", "escalated", "resolved",
  "rto_confirmed", "closed", "opted_out",
];
const TERMINAL = new Set(["resolved", "rto_confirmed", "closed", "opted_out"]);
const PAGE_SIZE = 25;

const STATE_COLOR = {
  resolved: "#059669",
  rto_confirmed: "#ea580c",
  escalated: "#f97316",
  write_pending: "#d97706",
  uncertain: "#d97706",
  reminded: "#ca8a04",
  opted_out: "#dc2626",
  closed: "#78716c",
  contacted: "#2563eb",
  collecting: "#0284c7",
  confirming: "#0891b2",
  detected: "#a8a29e",
};

function fmtDuration(sec) {
  if (sec === null || sec === undefined) return "—";
  if (sec < 60) return `${Math.round(sec)}s`;
  if (sec < 3600) return `${Math.round(sec / 60)}m`;
  return `${(sec / 3600).toFixed(1)}h`;
}

function LogoMark() {
  return (
    <svg width="24" height="24" viewBox="0 0 64 64" fill="none" aria-hidden="true">
      <rect width="64" height="64" rx="14" fill="currentColor" />
      <path d="M16 44V20h10l12 15V20h10v24H38L26 29v15H16z" fill="var(--bg)" />
      <circle cx="48" cy="18" r="5" fill="var(--accent)" />
    </svg>
  );
}

export default function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem("ndr-theme") || "light");
  const [me, setMe] = useState(undefined);
  const [view, setView] = useState(() => readViewFromHash());
  const [caseId, setCaseId] = useState(null);
  const [status, setStatus] = useState(null);
  const [toast, setToast] = useState(null);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [mobileMenu, setMobileMenu] = useState(false);
  const [online, setOnline] = useState(() => navigator.onLine);
  const [scrollPct, setScrollPct] = useState(0);

  const navigate = useCallback((nextView) => {
    setCaseId(null);
    setMobileMenu(false);
    setView(nextView);
    const targetHash = VIEW_TO_HASH[nextView];
    if (targetHash && window.location.hash !== targetHash) {
      window.location.hash = targetHash;
    }
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, []);

  useEffect(() => {
    const onHash = () => setView(readViewFromHash());
    const onOnline = () => setOnline(true);
    const onOffline = () => setOnline(false);
    window.addEventListener("hashchange", onHash);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("hashchange", onHash);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, []);

  useEffect(() => {
    const onScroll = () => {
      const h = document.documentElement.scrollHeight - window.innerHeight;
      setScrollPct(h > 0 ? Math.min(100, (window.scrollY / h) * 100) : 0);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("ndr-theme", theme);
  }, [theme]);

  useEffect(() => {
    fetchPublicStatus().then(setStatus).catch(() => setStatus(null));
    api("/me")
      .then((u) => {
        setMe(u);
        if (!window.location.hash || window.location.hash === "#/" || window.location.hash === "#/login") {
          setView("console");
        }
      })
      .catch(() => setMe(null));
  }, []);

  useEffect(() => {
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      } else if (e.key === "Escape") {
        setPaletteOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const notify = useCallback((msg, kind = "ok") => {
    setToast({ msg, kind });
    setTimeout(() => setToast((t) => (t?.msg === msg ? null : t)), 3000);
  }, []);

  const signOut = async () => {
    await api("/logout", { method: "POST" }).catch(() => {});
    setMe(null);
    navigate("landing");
    notify("Signed out");
  };

  const openConsole = () => {
    navigate(me ? "console" : "login");
  };

  return (
    <div className="shell">
      <div className="splash" aria-hidden="true">
        <LogoMark />
        <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)", letterSpacing: "0.08em" }}>
          DELLIVERY · NDR RESCUE
        </span>
        <div className="splash-bar"><i /></div>
      </div>
      <div className="scroll-progress" style={{ width: `${scrollPct}%` }} aria-hidden="true" />
      {!online && (
        <div className="offline-bar" role="status">
          You appear to be offline — live API calls will fail until your connection returns.
        </div>
      )}
      <header className="nav">
        <div className="nav-inner">
          <button className="brand" onClick={() => navigate(me ? "console" : "landing")}>
            <LogoMark />
            <span>Dellivery</span>
            <span className="brand-divider">/</span>
            <span className="brand-tag">NDR Rescue</span>
          </button>

          <nav className="nav-tabs" aria-label="Primary">
            <button className={`tab ${view === "landing" ? "active" : ""}`} onClick={() => navigate("landing")}>Overview</button>
            <button className={`tab ${view === "sim" ? "active" : ""}`} onClick={() => navigate("sim")}>Simulator</button>
            <button className={`tab ${view === "sandbox" ? "active" : ""}`} onClick={() => navigate("sandbox")}>TMS Feed</button>
            <button className={`tab ${view === "eval" ? "active" : ""}`} onClick={() => navigate("eval")}>Eval Lab</button>
            <button className={`tab ${view === "arch" ? "active" : ""}`} onClick={() => navigate("arch")}>Arch</button>
            <button className={`tab ${view === "safety" ? "active" : ""}`} onClick={() => navigate("safety")}>Safety</button>
            <button className={`tab ${view === "api" ? "active" : ""}`} onClick={() => navigate("api")}>API</button>
            <button className={`tab ${view === "about" ? "active" : ""}`} onClick={() => navigate("about")}>Story</button>
            <button className={`tab ${view === "console" || view === "login" ? "active" : ""}`} onClick={openConsole}>Cases</button>
          </nav>

          <span className="grow" />

          <button className="kbd-btn" onClick={() => setPaletteOpen(true)} title="Open command palette">
            <span>Jump…</span>
            <span className="kbd">⌘K</span>
          </button>

          {status?.ok && (
            <span className="status-dot" title={`Worker: ${status.worker_mode} · Interpreter: ${status.interpreter}`}>
              <i /> Live
            </span>
          )}

          <button
            className="btn btn-icon"
            onClick={() => setTheme((t) => (t === "light" ? "dark" : "light"))}
            aria-label="Toggle theme"
            title="Switch theme"
          >
            {theme === "light" ? "☾" : "☀"}
          </button>

          <button
            className="btn btn-icon mobile-menu-btn"
            onClick={() => setMobileMenu((v) => !v)}
            aria-label="Toggle navigation menu"
            aria-expanded={mobileMenu}
          >
            {mobileMenu ? "✕" : "☰"}
          </button>

          {me ? (
            <button className="btn btn-sm" onClick={signOut}>sign out</button>
          ) : (
            <button className="btn btn-ink btn-sm" onClick={openConsole}>Sign in</button>
          )}
        </div>
        {mobileMenu && (
          <nav className="mobile-drawer" aria-label="Mobile navigation">
            <button className={`mobile-link ${view === "landing" ? "active" : ""}`} onClick={() => navigate("landing")}>Overview</button>
            <button className={`mobile-link ${view === "sim" ? "active" : ""}`} onClick={() => navigate("sim")}>Live Simulator</button>
            <button className={`mobile-link ${view === "sandbox" ? "active" : ""}`} onClick={() => navigate("sandbox")}>Live TMS Feed</button>
            <button className={`mobile-link ${view === "eval" ? "active" : ""}`} onClick={() => navigate("eval")}>Evaluation Lab</button>
            <button className={`mobile-link ${view === "arch" ? "active" : ""}`} onClick={() => navigate("arch")}>Architecture</button>
            <button className={`mobile-link ${view === "safety" ? "active" : ""}`} onClick={() => navigate("safety")}>Safety &amp; PII</button>
            <button className={`mobile-link ${view === "api" ? "active" : ""}`} onClick={() => navigate("api")}>API Docs</button>
            <button className={`mobile-link ${view === "about" ? "active" : ""}`} onClick={() => navigate("about")}>Build Story</button>
            <button className={`mobile-link ${view === "console" || view === "login" ? "active" : ""}`} onClick={openConsole}>Ops Console</button>
          </nav>
        )}
      </header>

      <main style={{ flex: 1 }}>
        {me === undefined ? (
          <div className="wrap-wide">
            <div className="skel" style={{ height: 42, width: 260, marginBottom: 16 }} />
            <div className="skel" style={{ height: 260 }} />
          </div>
        ) : view === "landing" ? (
          <Landing
            theme={theme}
            status={status}
            onOpenSimulator={() => navigate("sim")}
            onOpenConsole={openConsole}
            onOpenEval={() => navigate("eval")}
            onOpenSandbox={() => navigate("sandbox")}
          />
        ) : view === "sim" ? (
          <Simulator onNotify={notify} />
        ) : view === "sandbox" ? (
          <SandboxPage onNotify={notify} onOpenSimulator={() => navigate("sim")} />
        ) : view === "eval" ? (
          <EvalLab />
        ) : view === "arch" ? (
          <ArchPage />
        ) : view === "safety" ? (
          <SafetyPage />
        ) : view === "api" ? (
          <ApiDocsPage onNotify={notify} />
        ) : view === "about" ? (
          <AboutPage onOpenConsole={openConsole} onOpenSimulator={() => navigate("sim")} />
        ) : view === "notfound" ? (
          <NotFound onGoHome={() => navigate("landing")} />
        ) : view === "login" || !me ? (
          <Login
            onDone={() =>
              api("/me").then((u) => {
                setMe(u);
                navigate("console");
                notify("Signed in");
              })
            }
          />
        ) : caseId ? (
          <CaseView
            id={caseId}
            onBack={() => setCaseId(null)}
            onAuthLost={() => { setMe(null); navigate("login"); }}
            onNotify={notify}
          />
        ) : (
          <CaseList
            onOpen={setCaseId}
            onAuthLost={() => { setMe(null); navigate("login"); }}
            onNotify={notify}
          />
        )}
      </main>

      <footer className="footer">
        <div className="wrap footer-grid">
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
              <LogoMark />
              <strong style={{ color: "var(--ink)" }}>Dellivery · NDR Rescue</strong>
            </div>
            <p className="dim" style={{ margin: 0, maxWidth: 340 }}>
              Multilingual COD delivery recovery with deterministic policy, PostgreSQL invariants, and verified TMS write-back.
            </p>
          </div>
          <div className="footer-links">
            <button onClick={() => navigate("landing")}>Overview</button>
            <button onClick={() => navigate("sim")}>Simulator</button>
            <button onClick={() => navigate("sandbox")}>TMS Feed</button>
            <button onClick={() => navigate("eval")}>Eval Lab</button>
            <button onClick={() => navigate("arch")}>Architecture</button>
            <button onClick={() => navigate("safety")}>Safety &amp; PII</button>
            <button onClick={() => navigate("api")}>API Docs</button>
            <button onClick={() => navigate("about")}>Build Story</button>
            <button onClick={openConsole}>Ops Console</button>
          </div>
          <div className="mono" style={{ textAlign: "right", fontSize: 11.5 }}>
            <div>{status ? `${status.interpreter} · ${status.worker_mode} worker` : "Postgres 16 · FastAPI · React 18"}</div>
            <div className="dim" style={{ marginTop: 4 }}>India AI Open · Round 2 · FDE Build</div>
          </div>
        </div>
      </footer>

      {paletteOpen && (
        <CommandPalette
          onClose={() => setPaletteOpen(false)}
          actions={[
            { label: "Overview & ROI Calculator", hint: "#/", run: () => navigate("landing") },
            { label: "Live WhatsApp Simulator", hint: "#/simulator", run: () => navigate("sim") },
            { label: "Live TMS Sandbox Explorer (2,000 events)", hint: "#/sandbox", run: () => navigate("sandbox") },
            { label: "Evaluation Lab (Benchmarks)", hint: "#/eval", run: () => navigate("eval") },
            { label: "Architecture & State Machine", hint: "#/architecture", run: () => navigate("arch") },
            { label: "Safety, Consent & PII Masker", hint: "#/safety", run: () => navigate("safety") },
            { label: "API Docs & cURL Reference", hint: "#/api", run: () => navigate("api") },
            { label: "5-Day Build Story & Week-1 Metrics", hint: "#/about", run: () => navigate("about") },
            { label: "Ops Console (Cases)", hint: "#/console", run: openConsole },
            { label: `Switch to ${theme === "light" ? "Dark" : "Light"} Mode`, hint: "Theme", run: () => setTheme((t) => (t === "light" ? "dark" : "light")) },
          ]}
        />
      )}

      {toast && <div className={`toast ${toast.kind}`} role="status">{toast.msg}</div>}
    </div>
  );
}

function CommandPalette({ actions, onClose }) {
  const [q, setQ] = useState("");
  const items = actions.filter((a) => a.label.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="backdrop" onClick={onClose}>
      <div className="panel palette" onClick={(e) => e.stopPropagation()}>
        <input
          autoFocus
          className="palette-input"
          placeholder="Type a command or page…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <div className="palette-list">
          {items.map((a) => (
            <button
              key={a.label}
              className="palette-item"
              onClick={() => { a.run(); onClose(); }}
            >
              <span>{a.label}</span>
              <span className="kbd">{a.hint}</span>
            </button>
          ))}
          {items.length === 0 && <div className="dim" style={{ padding: 14, fontSize: 13 }}>No matching commands</div>}
        </div>
      </div>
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
    <div className="wrap">
      <div className="panel login-card">
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 6 }}>
          <LogoMark />
          <h1 style={{ fontSize: 22 }}>Ops Console</h1>
        </div>
        <p className="dim" style={{ margin: "0 0 20px", fontSize: 13 }}>
          Operator sign-in protected by Argon2id and lockout throttling.
        </p>
        <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <label className="field">
            email
            <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" placeholder="ops@dellivery.example" required />
          </label>
          <label className="field">
            password
            <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
          </label>
          {error && <div role="alert" className="alert-err">{error}</div>}
          <button className="btn btn-ink" type="submit" disabled={busy}>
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

function CaseList({ onOpen, onAuthLost, onNotify }) {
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

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!autoRefresh) return undefined;
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [autoRefresh, load]);

  const exportCsv = () => {
    const head = ["awb", "state", "reason_code", "language", "opted_out", "last_intent_status", "updated_at"];
    const lines = [head.join(","), ...rows.map((r) => head.map((k) => JSON.stringify(r[k] ?? "")).join(","))];
    const blob = new Blob([lines.join("\n")], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "ndr-cases.csv";
    a.click();
    URL.revokeObjectURL(a.href);
    onNotify?.(`Exported ${rows.length} cases to CSV`, "ok");
  };

  return (
    <section className="wrap-wide">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16, flexWrap: "wrap", gap: 10 }}>
        <div>
          <h2 style={{ fontSize: 22 }}>Operations Console</h2>
          <p className="dim" style={{ margin: "2px 0 0", fontSize: 13 }}>Live shipment recovery queue with verified read-back counts.</p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn btn-sm" onClick={exportCsv} disabled={rows.length === 0}>Export CSV</button>
          <button className="btn btn-sm" onClick={load}>↻ Refresh</button>
        </div>
      </div>

      {metrics ? <Metrics m={metrics} onPickState={(s) => { setOffset(0); setState(s === state ? "" : s); }} /> : (
        <div className="metrics-strip">
          {[1, 2, 3, 4, 5].map((n) => <div key={n} className="panel m-card"><div className="skel" style={{ height: 32 }} /></div>)}
        </div>
      )}

      {/* Quick Filter Chips */}
      <div className="chip-grid" style={{ marginBottom: 12 }}>
        {[
          { label: "All", s: "", r: false },
          { label: "Needs Review", s: "", r: true },
          { label: "Resolved", s: "resolved", r: false },
          { label: "Escalated", s: "escalated", r: false },
          { label: "Opted Out", s: "opted_out", r: false },
        ].map((q) => {
          const on = state === q.s && review === q.r;
          return (
            <button key={q.label} className={`chip ${on ? "active" : ""}`} onClick={() => { setOffset(0); setState(q.s); setReview(q.r); }}>
              {q.label}
            </button>
          );
        })}
      </div>

      <div className="panel filter-bar">
        <select className="select" value={state} onChange={(e) => { setOffset(0); setState(e.target.value); }} aria-label="Filter by state">
          <option value="">All states</option>
          {STATES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <input
          className="input mono"
          style={{ flex: 1, minWidth: 180 }}
          value={awb}
          onChange={(e) => { setOffset(0); setAwb(e.target.value); }}
          placeholder="starts with"
        />
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
          <input type="checkbox" checked={review} onChange={(e) => { setOffset(0); setReview(e.target.checked); }} />
          needs a person
        </label>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
          <input type="checkbox" checked={autoRefresh} onChange={(e) => setAutoRefresh(e.target.checked)} />
          auto-refresh
        </label>
      </div>

      {error && <div role="alert" className="alert-err" style={{ marginBottom: 12 }}>{error}</div>}

      <div className="panel" style={{ overflow: "hidden" }}>
        <div className="table-wrap">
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
                [1, 2, 3].map((n) => <tr key={n}><td colSpan="6"><div className="skel" /></td></tr>)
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
                      {r.opted_out && <span className="badge badge-danger" style={{ marginLeft: 8 }}>stopped</span>}
                    </td>
                    <td><span className={`badge badge-${r.state}`}>{r.state}</span></td>
                    <td className="mono dim" style={{ fontSize: 11.5 }}>{r.reason_code}</td>
                    <td>{r.language || "—"}</td>
                    <td>{r.last_intent_status ? <span className={`badge badge-${r.last_intent_status}`}>{r.last_intent_status}</span> : "—"}</td>
                    <td className="mono dim" style={{ fontSize: 11.5 }}>{new Date(r.updated_at).toLocaleString()}</td>
                  </tr>
                ))
              )}
              {!loading && rows.length === 0 && (
                <tr><td colSpan="6" style={{ textAlign: "center", padding: 34, color: "var(--ink-3)" }}>No matching cases.</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="pager">
          <span>Showing {rows.length} cases · offset {offset}</span>
          <div style={{ display: "flex", gap: 6 }}>
            <button className="btn btn-sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Prev</button>
            <button className="btn btn-sm" disabled={rows.length < PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</button>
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
  const entries = Object.entries(m.cases_by_state || {}).sort((a, b) => b[1] - a[1]);

  const cards = [
    ["cases", total, ""],
    ["verified rescues", i.rescued ?? 0, "c-ok"],
    ["rescued %", `${rescuedPct}%`, "c-ok"],
    ["median resolve", fmtDuration(s.median_resolve_seconds), ""],
    ["return confirmed", i.rto_confirmed ?? 0, "c-accent"],
    ["resolved by a person", i.operator_resolved ?? 0, "c-accent"],
    ["waiting on the tms", i.unconfirmed ?? 0, "c-warn"],
    ["needs review", i.needs_review ?? 0, i.needs_review > 0 ? "c-warn" : ""],
    ["contacted", s.contacted ?? total, ""],
    ["write refused", i.failed ?? 0, i.failed > 0 ? "c-danger" : ""],
  ];

  return (
    <div>
      <div className="metrics metrics-strip">
        {cards.map(([label, val, cls]) => (
          <div key={label} className={`panel m-card ${cls}`}>
            <span>{label}</span>
            <b>{val}</b>
          </div>
        ))}
      </div>
      {total > 0 && (
        <div className="panel dist-wrap">
          <div className="dist-track">
            {entries.map(([st, count]) => (
              <button
                key={st}
                className="dist-seg"
                title={`${st}: ${count}`}
                style={{ width: `${(100 * count) / total}%`, background: STATE_COLOR[st] || "#78716c" }}
                onClick={() => onPickState(st)}
              />
            ))}
          </div>
          <div className="dist-legend">
            {entries.map(([st, count]) => (
              <span key={st} style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer" }} onClick={() => onPickState(st)}>
                <i style={{ width: 7, height: 7, borderRadius: 99, background: STATE_COLOR[st] || "#78716c", display: "inline-block" }} />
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
  const [confirm, setConfirm] = useState(null);
  const [actorFilter, setActorFilter] = useState("all");
  const guard = useGuard(onAuthLost);

  const load = useCallback(
    () => api(`/cases/${id}`).then((res) => { setD(res); setError(""); }).catch((e) => { guard(e); setError(e.message); }),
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
      <section className="wrap-wide">
        <button className="btn btn-sm" onClick={onBack}>← back</button>
        {error ? <div className="alert-err" style={{ marginTop: 14 }}>{error}</div> : <div className="skel" style={{ height: 280, marginTop: 16 }} />}
      </section>
    );
  }

  const c = d.case;
  const review = d.intents.filter((i) => i.status === "needs_review");
  const isTerminal = TERMINAL.has(c.state);
  const timeline = d.timeline.filter((e) => actorFilter === "all" || e.actor === actorFilter);

  return (
    <section className="wrap-wide">
      <button className="btn btn-sm" onClick={onBack}>← back to cases</button>

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 16, flexWrap: "wrap", margin: "16px 0" }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <h2 className="mono" style={{ fontSize: 24 }}>{c.awb}</h2>
            <span className={`badge badge-${c.state}`}>{c.state}</span>
            {c.opted_out && <span className="badge badge-danger">customer stopped</span>}
          </div>
          <p className="dim" style={{ margin: "4px 0 0", fontSize: 13 }}>
            {c.brand || "Dellivery"} · <span className="mono">{c.reason_code}</span> · {c.language || "unknown lang"}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn btn-accent btn-sm" disabled={busy || c.state === "escalated" || isTerminal} onClick={() => act(`/cases/${id}/takeover`, undefined, "Taken over")}>
            take over
          </button>
          <button
            className="btn btn-danger btn-sm"
            disabled={busy || isTerminal}
            onClick={() => setConfirm({ title: "Close this case?", body: `Move ${c.awb} to closed permanently.`, run: () => act(`/cases/${id}/close`, undefined, "Case closed") })}
          >
            close case
          </button>
          <button className="btn btn-sm" onClick={load} disabled={busy}>↻</button>
        </div>
      </div>

      {error && <div role="alert" className="alert-err" style={{ marginBottom: 12 }}>{error}</div>}

      {review.map((i) => (
        <div key={i.id} className="review-box">
          <div>
            <strong>{i.kind}</strong> could not be verified ({i.review_reason || "unknown"}). Check the courier, then decide:
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn btn-ok btn-sm" disabled={busy} onClick={() => setConfirm({ title: "Mark write confirmed?", body: `Counts ${i.kind} as confirmed (operator), separate from read-back rescues.`, run: () => act(`/intents/${i.id}/resolve`, { outcome: "confirmed" }, "Resolved as confirmed") })}>
              it happened
            </button>
            <button className="btn btn-danger btn-sm" disabled={busy} onClick={() => setConfirm({ title: "Mark write failed?", body: `Records ${i.kind} as failed (operator).`, run: () => act(`/intents/${i.id}/resolve`, { outcome: "failed" }, "Resolved as failed") })}>
              it did not
            </button>
          </div>
        </div>
      ))}

      <div className="detail-grid">
        <div className="panel" style={{ overflow: "hidden" }}>
          <div className="wa-bar">
            <div className="wa-ava">D</div>
            <div>
              <div style={{ fontWeight: 600, fontSize: 13.5 }}>conversation</div>
              <div style={{ fontSize: 11, opacity: 0.85 }}>{c.awb}</div>
            </div>
          </div>
          <ul className="wa-feed" style={{ background: "var(--wa-bg)", minHeight: 320, maxHeight: 460 }}>
            {d.messages.map((m) => (
              <li key={m.seq} className={`msg ${m.direction}`}>
                <div className="msg-meta">
                  <span>{m.author}</span>
                  {m.direction === "outbound" && !m.released && (
                    <span style={{ color: "var(--warn)" }}>{m.withheld ? "withheld" : "not yet shown"}</span>
                  )}
                </div>
                <div>{m.purged ? <em>text removed (retention)</em> : m.text}</div>
              </li>
            ))}
          </ul>
          {c.state === "escalated" && !c.opted_out && (
            <form className="msg-compose" onSubmit={(e) => { e.preventDefault(); if (text.trim()) { act(`/cases/${id}/message`, { text: text.trim() }, "Queued via release door"); setText(""); } }}>
              <input className="input" value={text} onChange={(e) => setText(e.target.value)} placeholder="message to the customer" maxLength={1000} />
              <button className="btn btn-ink btn-sm" type="submit" disabled={busy || !text.trim()}>send</button>
            </form>
          )}
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="panel panel-pad">
            <h3 style={{ fontSize: 14.5, marginBottom: 10 }}>writes &amp; intents</h3>
            {d.intents.length === 0 ? (
              <p className="dim" style={{ margin: 0, fontSize: 13 }}>No TMS writes attempted yet.</p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {d.intents.map((i) => (
                  <div key={i.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "9px 12px", borderRadius: 8, background: "var(--surface-2)" }}>
                    <div>
                      <strong className="mono" style={{ fontSize: 12 }}>{i.kind}</strong>
                      <button
                        className="chip"
                        style={{ marginLeft: 8, padding: "2px 6px", fontSize: 10 }}
                        onClick={() => { navigator.clipboard?.writeText(i.id); onNotify?.("Copied Idempotency-Key"); }}
                      >
                        copy key
                      </button>
                    </div>
                    <span className={`badge badge-${i.status}`}>{i.status}{i.confirmed_via ? ` (${i.confirmed_via})` : ""}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="panel panel-pad">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10, flexWrap: "wrap", gap: 8 }}>
              <h3 style={{ fontSize: 14.5 }}>immutable timeline</h3>
              <div className="chip-grid">
                {["all", "tms", "policy", "model", "operator"].map((a) => (
                  <button key={a} className={`chip ${actorFilter === a ? "active" : ""}`} style={{ padding: "2px 7px", fontSize: 10.5 }} onClick={() => setActorFilter(a)}>
                    {a}
                  </button>
                ))}
              </div>
            </div>
            <ul className="tl">
              {timeline.map((e, n) => (
                <li key={n} className={`tl-row a-${e.actor}`}>
                  <div className="tl-meta">
                    <span className="mono dim" style={{ fontSize: 10.5 }}>{new Date(e.at).toLocaleTimeString()}</span>
                    <strong>{e.kind}</strong>
                    <span className="badge">{e.actor}</span>
                  </div>
                  <div className="tl-json">
                    {Object.entries(e.data || {}).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join("  ")}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>

      {confirm && (
        <div className="backdrop" role="dialog" aria-modal="true" onClick={() => setConfirm(null)}>
          <div className="panel modal" onClick={(e) => e.stopPropagation()}>
            <h3 style={{ fontSize: 18, marginBottom: 8 }}>{confirm.title}</h3>
            <p className="dim" style={{ margin: "0 0 18px", fontSize: 13.5 }}>{confirm.body}</p>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button className="btn btn-sm" onClick={() => setConfirm(null)}>Cancel</button>
              <button className="btn btn-ink btn-sm" onClick={async () => { const fn = confirm.run; setConfirm(null); await fn(); }}>Confirm</button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
