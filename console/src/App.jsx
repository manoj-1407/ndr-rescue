import React, { useCallback, useEffect, useState } from "react";
import { api, ApiError, fetchPublicStatus } from "./api.js";
import AboutPage from "./AboutPage.jsx";
import ApiDocsPage from "./ApiDocsPage.jsx";
import ArchPage from "./ArchPage.jsx";
import BrandsPage from "./BrandsPage.jsx";
import EvalLab from "./EvalLab.jsx";
import {
  IconBook, IconBrand, IconChart, IconChevronRight, IconCode,
  IconCopy, IconDatabase, IconDownload, IconFlask, IconHome,
  IconInbox, IconLayers, IconLogOut, IconMenu, IconMoon,
  IconRefresh, IconSearch, IconShield, IconSidebar, IconSun,
  IconChat, IconAlert, IconX, IconSend,
} from "./Icons.jsx";
import Landing from "./Landing.jsx";
import NotFound from "./NotFound.jsx";
import PlaygroundPage from "./PlaygroundPage.jsx";
import SafetyPage from "./SafetyPage.jsx";
import SandboxPage from "./SandboxPage.jsx";
import Simulator from "./Simulator.jsx";

const STATES = [
  "detected", "contacted", "reminded", "collecting", "confirming",
  "write_pending", "uncertain", "escalated", "resolved",
  "rto_confirmed", "closed", "opted_out",
];
const TERMINAL = new Set(["resolved", "rto_confirmed", "closed", "opted_out"]);
const PAGE_SIZE = 25;

const STATE_COLOR = {
  resolved: "#0d7a5f",
  rto_confirmed: "#d9531e",
  escalated: "#ea580c",
  write_pending: "#b45309",
  uncertain: "#b45309",
  reminded: "#ca8a04",
  opted_out: "#b91c1c",
  closed: "#78716c",
  contacted: "#1d4ed8",
  collecting: "#0284c7",
  confirming: "#0891b2",
  detected: "#959cab",
};

const NAV_GROUPS = [
  {
    label: "Operations",
    items: [
      { path: "/ops", label: "Ops Console", icon: IconInbox },
      { path: "/simulator", label: "Live Simulator", icon: IconChat },
      { path: "/tms-feed", label: "TMS Feed", icon: IconDatabase },
      { path: "/brands", label: "Brand Configs", icon: IconLayers },
    ],
  },
  {
    label: "Verification",
    items: [
      { path: "/playground", label: "Policy & PII Lab", icon: IconFlask },
      { path: "/benchmarks", label: "Eval Lab", icon: IconChart },
    ],
  },
  {
    label: "System",
    items: [
      { path: "/architecture", label: "Architecture", icon: IconLayers },
      { path: "/safety", label: "Safety & Legal", icon: IconShield },
      { path: "/api-docs", label: "API Docs", icon: IconCode },
      { path: "/story", label: "Build Story", icon: IconBook },
    ],
  },
];

const ROUTE_META = {
  "/": { title: "Overview", group: "Dellivery" },
  "/ops": { title: "Ops Console", group: "Operations" },
  "/simulator": { title: "Live Simulator", group: "Operations" },
  "/tms-feed": { title: "TMS Feed", group: "Operations" },
  "/brands": { title: "Brand Configs", group: "Operations" },
  "/playground": { title: "Policy & PII Lab", group: "Verification" },
  "/benchmarks": { title: "Eval Lab", group: "Verification" },
  "/architecture": { title: "Architecture", group: "System" },
  "/safety": { title: "Safety & Legal", group: "System" },
  "/api-docs": { title: "API Docs", group: "System" },
  "/story": { title: "Build Story", group: "System" },
  "/login": { title: "Operator Sign In", group: "Operations" },
};

function parseRoute(pathname) {
  const clean = pathname.replace(/\/+$/, "") || "/";
  if (clean === "/console") return { route: "/ops", caseId: null, legacyConsole: true };
  if (clean.startsWith("/ops/cases/")) {
    return { route: "/ops/case", caseId: decodeURIComponent(clean.slice("/ops/cases/".length)), legacyConsole: false };
  }
  if (clean in ROUTE_META) return { route: clean, caseId: null, legacyConsole: false };
  return { route: "/404", caseId: null, legacyConsole: false };
}

function fmtDuration(sec) {
  if (sec === null || sec === undefined) return "—";
  if (sec < 60) return `${Math.round(sec)}s`;
  if (sec < 3600) return `${Math.round(sec / 60)}m`;
  return `${(sec / 3600).toFixed(1)}h`;
}

export default function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem("ndr-theme") || "light");
  const [pathname, setPathname] = useState(() => window.location.pathname);
  const [me, setMe] = useState(undefined);
  const [status, setStatus] = useState(null);
  const [toast, setToast] = useState(null);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("ndr-side-collapsed") === "1");
  const [mobileOpen, setMobileOpen] = useState(false);
  const [online, setOnline] = useState(() => navigator.onLine);
  const [scrollPct, setScrollPct] = useState(0);

  const parsed = parseRoute(pathname);
  const { route, caseId } = parsed;

  const go = useCallback((to) => {
    setMobileOpen(false);
    if (window.location.pathname !== to) {
      window.history.pushState({}, "", to);
    }
    setPathname(to);
    window.scrollTo({ top: 0, behavior: "instant" });
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("ndr-theme", theme);
  }, [theme]);

  useEffect(() => {
    localStorage.setItem("ndr-side-collapsed", collapsed ? "1" : "0");
  }, [collapsed]);

  useEffect(() => {
    const meta = ROUTE_META[route];
    document.title = route === "/ops/case"
      ? `Case ${caseId?.slice(0, 8) || ""} — Dellivery NDR Rescue`
      : meta
        ? `${meta.title} — Dellivery NDR Rescue`
        : "Not Found — Dellivery NDR Rescue";
  }, [route, caseId]);

  useEffect(() => {
    const onPop = () => setPathname(window.location.pathname);
    const onOnline = () => setOnline(true);
    const onOffline = () => setOnline(false);
    const onScroll = () => {
      const h = document.documentElement.scrollHeight - window.innerHeight;
      setScrollPct(h > 0 ? Math.min(100, (window.scrollY / h) * 100) : 0);
    };
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      } else if (e.key === "Escape") {
        setPaletteOpen(false);
        setMobileOpen(false);
      }
    };
    window.addEventListener("popstate", onPop);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("popstate", onPop);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  useEffect(() => {
    fetchPublicStatus().then(setStatus).catch(() => setStatus(null));
    api("/me").then(setMe).catch(() => setMe(null));
  }, []);

  const notify = useCallback((msg, kind = "ok") => {
    setToast({ msg, kind });
    setTimeout(() => setToast((t) => (t?.msg === msg ? null : t)), 3000);
  }, []);

  const signOut = async () => {
    await api("/logout", { method: "POST" }).catch(() => {});
    setMe(null);
    go("/");
    notify("Signed out", "ok");
  };

  const toggleTheme = () => setTheme((t) => (t === "light" ? "dark" : "light"));

  const paletteActions = [
    { label: "Overview & ROI Calculator", hint: "/", run: () => go("/") },
    { label: "Ops Console (Cases Queue)", hint: "/ops", run: () => go("/ops") },
    { label: "Live WhatsApp Simulator", hint: "/simulator", run: () => go("/simulator") },
    { label: "TMS Feed Explorer (2,000 events)", hint: "/tms-feed", run: () => go("/tms-feed") },
    { label: "Brand Configs & NDR Polling (G2)", hint: "/brands", run: () => go("/brands") },
    { label: "Date, PII & Policy Lab", hint: "/playground", run: () => go("/playground") },
    { label: "Evaluation Lab (Benchmarks)", hint: "/benchmarks", run: () => go("/benchmarks") },
    { label: "Architecture & State Machine", hint: "/architecture", run: () => go("/architecture") },
    { label: "Safety & Legal Compliance", hint: "/safety", run: () => go("/safety") },
    { label: "API Docs & cURL Reference", hint: "/api-docs", run: () => go("/api-docs") },
    { label: "5-Day Build Story", hint: "/story", run: () => go("/story") },
    { label: `Switch to ${theme === "light" ? "Dark" : "Light"} Theme`, hint: "theme", run: toggleTheme },
  ];

  // ==================== CLEAN LANDING SHELL (/) ====================
  if (route === "/") {
    return (
      <div className="mkt-shell">
        <div className="scroll-progress" style={{ width: `${scrollPct}%` }} aria-hidden="true" />
        {!online && <div className="offline-bar">You are offline — live requests are paused.</div>}
        <header className="mkt-nav">
          <div className="mkt-nav-inner">
            <button className="brand-btn" onClick={() => go("/")}>
              <IconBrand size={25} />
              <span>Dellivery</span>
              <span className="brand-sub">NDR Rescue</span>
            </button>
            <nav className="mkt-links" aria-label="Product">
              <a className="mkt-link" href="/simulator" onClick={(e) => { e.preventDefault(); go("/simulator"); }}>Simulator</a>
              <a className="mkt-link" href="/tms-feed" onClick={(e) => { e.preventDefault(); go("/tms-feed"); }}>TMS Feed</a>
              <a className="mkt-link" href="/playground" onClick={(e) => { e.preventDefault(); go("/playground"); }}>Policy Lab</a>
              <a className="mkt-link" href="/benchmarks" onClick={(e) => { e.preventDefault(); go("/benchmarks"); }}>Benchmarks</a>
              <a className="mkt-link" href="/architecture" onClick={(e) => { e.preventDefault(); go("/architecture"); }}>Architecture</a>
              <a className="mkt-link" href="/story" onClick={(e) => { e.preventDefault(); go("/story"); }}>Story</a>
            </nav>
            <span className="grow" />
            <button className="kbd-trigger" onClick={() => setPaletteOpen(true)}>
              <IconSearch size={14} /> <span>Search</span> <span className="kbd">⌘K</span>
            </button>
            {status?.ok && <span className="live-pill desktop-only"><i /> Live</span>}
            <button className="btn btn-icon btn-ghost" onClick={toggleTheme} aria-label="Toggle theme">
              {theme === "light" ? <IconMoon /> : <IconSun />}
            </button>
            <button className="btn btn-brand btn-sm" onClick={() => go("/ops")}>
              {me ? "Open Console" : "Ops Console"}
            </button>
          </div>
        </header>

        <main style={{ flex: 1 }}>
          <Landing theme={theme} status={status} go={go} />
        </main>

        {paletteOpen && <CommandPalette actions={paletteActions} onClose={() => setPaletteOpen(false)} />}
        {toast && <div className={`toast ${toast.kind}`} role="status">{toast.msg}</div>}
      </div>
    );
  }

  // ==================== WORKSPACE SHELL (SIDEBAR + TOPBAR) ====================
  const meta = route === "/ops/case"
    ? { group: "Operations", title: "Case Detail" }
    : (ROUTE_META[route] || { group: "System", title: "Not Found" });

  let content = null;
  if (route === "/simulator") content = <Simulator onNotify={notify} />;
  else if (route === "/tms-feed") content = <SandboxPage onNotify={notify} onOpenSimulator={() => go("/simulator")} />;
  else if (route === "/brands") content = <BrandsPage me={me} onGoLogin={() => go("/login")} onNotify={notify} />;
  else if (route === "/playground") content = <PlaygroundPage />;
  else if (route === "/benchmarks") content = <EvalLab />;
  else if (route === "/architecture") content = <ArchPage />;
  else if (route === "/safety") content = <SafetyPage go={go} />;
  else if (route === "/api-docs") content = <ApiDocsPage onNotify={notify} />;
  else if (route === "/story") content = <AboutPage go={go} />;
  else if (route === "/404") content = <NotFound onGoHome={() => go("/")} />;
  else if (me === undefined) {
    content = (
      <div className="workspace-content">
        <div className="skel" style={{ height: 32, width: 220, marginBottom: 16 }} />
        <div className="skel" style={{ height: 240 }} />
      </div>
    );
  } else if (!me || route === "/login") {
    content = (
      <Login
        onDone={() =>
          api("/me").then((u) => {
            setMe(u);
            go(route === "/login" ? "/ops" : pathname);
            notify("Signed in to Ops Console", "ok");
          })
        }
      />
    );
  } else if (route === "/ops/case" && caseId) {
    content = (
      <CaseView
        id={caseId}
        onBack={() => go("/ops")}
        onAuthLost={() => { setMe(null); go("/login"); }}
        onNotify={notify}
      />
    );
  } else {
    content = (
      <CaseList
        onOpen={(id) => go(`/ops/cases/${id}`)}
        onAuthLost={() => { setMe(null); go("/login"); }}
        onNotify={notify}
      />
    );
  }

  return (
    <div className="app-shell">
      <div className="scroll-progress" style={{ width: `${scrollPct}%` }} aria-hidden="true" />
      {mobileOpen && <div className="sidebar-scrim" onClick={() => setMobileOpen(false)} />}

      <aside className={`sidebar ${collapsed ? "collapsed" : ""} ${mobileOpen ? "mobile-open" : ""}`} aria-label="Workspace navigation">
        <div className="sidebar-head">
          <button className="brand-btn" onClick={() => go("/")} style={{ overflow: "hidden" }}>
            <IconBrand size={25} />
            <span className="brand-text" style={{ whiteSpace: "nowrap" }}>Dellivery</span>
          </button>
          <span className="grow" />
          <button className="btn btn-icon btn-ghost mobile-only" onClick={() => setMobileOpen(false)} aria-label="Close menu">
            <IconX />
          </button>
        </div>

        <nav className="sidebar-nav">
          <div>
            <button className="side-link" onClick={() => go("/")} title="Overview">
              <IconHome /> <span className="side-label">Overview</span>
            </button>
          </div>
          {NAV_GROUPS.map((g) => (
            <div key={g.label}>
              <div className="nav-group-label">{g.label}</div>
              <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                {g.items.map((it) => {
                  const Icon = it.icon;
                  const active = route === it.path || (it.path === "/ops" && route === "/ops/case");
                  return (
                    <button
                      key={it.path}
                      className={`side-link ${active ? "active" : ""}`}
                      onClick={() => go(it.path)}
                      title={it.label}
                    >
                      <Icon /> <span className="side-label">{it.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        <div className="sidebar-foot">
          {me ? (
            <button className="side-link" onClick={signOut} title="Sign out">
              <IconLogOut /> <span className="side-label">sign out</span>
            </button>
          ) : (
            <button className="btn btn-brand btn-sm" style={{ width: "100%" }} onClick={() => go("/login")}>
              <span className="side-label">Sign in</span>
              {collapsed && <IconLogOut size={14} />}
            </button>
          )}
        </div>
      </aside>

      <div className="app-main">
        {!online && <div className="offline-bar">You are offline — live requests are paused.</div>}
        <header className="topbar">
          <button className="btn btn-icon btn-ghost mobile-only" onClick={() => setMobileOpen(true)} aria-label="Open menu">
            <IconMenu />
          </button>
          <button className="btn btn-icon btn-ghost desktop-only" onClick={() => setCollapsed((v) => !v)} aria-label="Toggle sidebar" title="Collapse sidebar">
            <IconSidebar />
          </button>

          <div className="breadcrumb" aria-label="Breadcrumb">
            <span>{meta.group}</span>
            <IconChevronRight size={13} />
            <strong>{meta.title}</strong>
            {route === "/ops/case" && caseId && (
              <>
                <IconChevronRight size={13} />
                <span className="mono" style={{ fontSize: 12 }}>{caseId.slice(0, 8)}</span>
              </>
            )}
          </div>

          <span className="grow" />

          <button className="kbd-trigger" onClick={() => setPaletteOpen(true)}>
            <IconSearch size={14} /> <span>Jump to…</span> <span className="kbd">⌘K</span>
          </button>
          {status?.ok && (
            <span className="live-pill desktop-only" title={`Interpreter: ${status.interpreter} · Worker: ${status.worker_mode}`}>
              <i /> Live
            </span>
          )}
          <button className="btn btn-icon btn-ghost" onClick={toggleTheme} aria-label="Toggle theme">
            {theme === "light" ? <IconMoon /> : <IconSun />}
          </button>
          {me && (
            <button className="btn btn-sm desktop-only" onClick={signOut}>sign out</button>
          )}
        </header>

        <main style={{ flex: 1 }}>{content}</main>
      </div>

      {paletteOpen && <CommandPalette actions={paletteActions} onClose={() => setPaletteOpen(false)} />}
      {toast && <div className={`toast ${toast.kind}`} role="status">{toast.msg}</div>}
    </div>
  );
}

function CommandPalette({ actions, onClose }) {
  const [q, setQ] = useState("");
  const items = actions.filter(
    (a) => a.label.toLowerCase().includes(q.toLowerCase()) || a.hint.toLowerCase().includes(q.toLowerCase())
  );
  return (
    <div className="backdrop" onClick={onClose}>
      <div className="card palette" onClick={(e) => e.stopPropagation()}>
        <input
          autoFocus
          className="palette-input"
          placeholder="Search pages, labs, or actions…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <div className="palette-list">
          {items.map((a) => (
            <button key={a.label} className="palette-item" onClick={() => { a.run(); onClose(); }}>
              <span>{a.label}</span>
              <span className="kbd">{a.hint}</span>
            </button>
          ))}
          {items.length === 0 && <div className="dim" style={{ padding: 14, fontSize: 13 }}>No matching routes</div>}
        </div>
      </div>
    </div>
  );
}

function Login({ onDone }) {
  const [mode, setMode] = useState("login"); // login | signup
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await api(mode === "signup" ? "/signup" : "/login", { method: "POST", body: { email, password } });
      onDone();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="workspace-content">
      <div className="card login-card">
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
          <IconBrand size={26} />
          <h1 style={{ fontSize: 22 }}>Ops Console</h1>
        </div>
        <div className="story-toggle" style={{ width: "100%", marginBottom: 16 }}>
          <button type="button" className={mode === "login" ? "active" : ""} style={{ flex: 1 }} onClick={() => { setMode("login"); setError(""); }}>
            Sign in
          </button>
          <button type="button" className={mode === "signup" ? "active" : ""} style={{ flex: 1 }} onClick={() => { setMode("signup"); setError(""); }}>
            Create account
          </button>
        </div>
        <p className="dim" style={{ margin: "0 0 18px", fontSize: 13 }}>
          {mode === "signup"
            ? "Creates your own isolated workspace tenant. Minimum 10-character password (stored as Argon2id)."
            : "Sign in with your operator account. Protected by Argon2id and login lockout throttling."}
        </p>
        <form onSubmit={submit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <label className="field">
            email
            <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" placeholder="you@company.com" required />
          </label>
          <label className="field">
            password
            <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={mode === "signup" ? "new-password" : "current-password"} placeholder={mode === "signup" ? "min 10 characters" : ""} required />
          </label>
          {error && <div role="alert" className="alert-err"><IconAlert size={15} /> {error}</div>}
          <button className="btn btn-brand" type="submit" disabled={busy}>
            {busy ? (mode === "signup" ? "Creating…" : "Signing in…") : (mode === "signup" ? "Create account" : "sign in")}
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
    <section className="workspace-content">
      <div className="page-head">
        <div>
          <h1>Operations Console</h1>
          <p>Live shipment recovery queue. Rescued counts reflect TMS read-back confirmations only.</p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn btn-sm" onClick={exportCsv} disabled={rows.length === 0}><IconDownload size={13} /> Export CSV</button>
          <button className="btn btn-sm" onClick={load}><IconRefresh size={13} /> Refresh</button>
        </div>
      </div>

      {metrics ? <Metrics m={metrics} onPickState={(s) => { setOffset(0); setState(s === state ? "" : s); }} /> : (
        <div className="metrics-grid">
          {[1, 2, 3, 4, 5].map((n) => <div key={n} className="card m-card"><div className="skel" style={{ height: 32 }} /></div>)}
        </div>
      )}

      <div className="chip-row" style={{ marginBottom: 12 }}>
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

      <div className="card toolbar">
        <select className="select" value={state} onChange={(e) => { setOffset(0); setState(e.target.value); }} aria-label="Filter by state">
          <option value="">All states</option>
          {STATES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <input className="input mono" style={{ flex: 1, minWidth: 180 }} value={awb} onChange={(e) => { setOffset(0); setAwb(e.target.value); }} placeholder="starts with" />
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
          <input type="checkbox" checked={review} onChange={(e) => { setOffset(0); setReview(e.target.checked); }} />
          needs a person
        </label>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
          <input type="checkbox" checked={autoRefresh} onChange={(e) => setAutoRefresh(e.target.checked)} />
          auto-refresh
        </label>
      </div>

      {error && <div role="alert" className="alert-err" style={{ marginBottom: 12 }}><IconAlert size={15} /> {error}</div>}

      <div className="card" style={{ overflow: "hidden" }}>
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>awb</th><th>state</th><th>reason</th><th>lang</th><th>last write</th><th>updated</th></tr>
            </thead>
            <tbody>
              {loading && rows.length === 0 ? (
                [1, 2, 3].map((n) => <tr key={n}><td colSpan="6"><div className="skel" /></td></tr>)
              ) : (
                rows.map((r) => (
                  <tr
                    key={r.id}
                    className="clickable"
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
                <tr><td colSpan="6" style={{ textAlign: "center", padding: 34, color: "var(--ink-3)" }}>No matching cases found.</td></tr>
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
    ["verified rescues", i.rescued ?? 0, "ok"],
    ["rescued %", `${rescuedPct}%`, "ok"],
    ["median resolve", fmtDuration(s.median_resolve_seconds), ""],
    ["return confirmed", i.rto_confirmed ?? 0, "accent"],
    ["resolved by a person", i.operator_resolved ?? 0, "accent"],
    ["waiting on the tms", i.unconfirmed ?? 0, "warn"],
    ["needs review", i.needs_review ?? 0, i.needs_review > 0 ? "warn" : ""],
    ["contacted", s.contacted ?? total, ""],
    ["write refused", i.failed ?? 0, i.failed > 0 ? "danger" : ""],
  ];

  return (
    <div>
      <div className="metrics metrics-grid">
        {cards.map(([label, val, cls]) => (
          <div key={label} className={`card m-card ${cls}`}>
            <span>{label}</span>
            <b>{val}</b>
          </div>
        ))}
      </div>
      {total > 0 && (
        <div className="card card-pad" style={{ padding: "12px 16px", marginBottom: 14 }}>
          <div className="dist-bar">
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
          <div style={{ display: "flex", flexWrap: "wrap", gap: 12, fontSize: 11.5 }} className="dim">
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
      <section className="workspace-content">
        <button className="btn btn-sm" onClick={onBack}>← back to cases</button>
        {error ? <div className="alert-err" style={{ marginTop: 14 }}>{error}</div> : <div className="skel" style={{ height: 280, marginTop: 16 }} />}
      </section>
    );
  }

  const c = d.case;
  const review = d.intents.filter((i) => i.status === "needs_review");
  const isTerminal = TERMINAL.has(c.state);
  const timeline = d.timeline.filter((e) => actorFilter === "all" || e.actor === actorFilter);

  return (
    <section className="workspace-content">
      <button className="btn btn-sm" onClick={onBack}>← cases</button>

      <div className="page-head" style={{ marginTop: 14 }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <h1 className="mono" style={{ fontSize: 22 }}>{c.awb}</h1>
            <span className={`badge badge-${c.state}`}>{c.state}</span>
            {c.opted_out && <span className="badge badge-danger">customer stopped</span>}
          </div>
          <p>{c.brand || "Dellivery"} · <span className="mono">{c.reason_code}</span> · {c.language || "unknown lang"}</p>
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
          <button className="btn btn-sm" onClick={load} disabled={busy}><IconRefresh size={13} /></button>
        </div>
      </div>

      {error && <div role="alert" className="alert-err" style={{ marginBottom: 12 }}><IconAlert size={15} /> {error}</div>}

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

      <div className="grid-2">
        <div className="card" style={{ overflow: "hidden" }}>
          <div className="wa-head">
            <div className="wa-avatar">D</div>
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
              <button className="btn btn-brand btn-sm" type="submit" disabled={busy || !text.trim()}><IconSend size={13} /> send</button>
            </form>
          )}
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card card-pad">
            <h3 style={{ fontSize: 14.5, marginBottom: 10 }}>writes &amp; intents</h3>
            {d.intents.length === 0 ? (
              <p className="dim" style={{ margin: 0, fontSize: 13 }}>No TMS writes attempted yet.</p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {d.intents.map((i) => (
                  <div key={i.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "9px 12px", borderRadius: 8, background: "var(--surface-2)" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <strong className="mono" style={{ fontSize: 12 }}>{i.kind}</strong>
                      <button className="chip" style={{ height: 22, fontSize: 10.5, padding: "0 7px", display: "inline-flex", alignItems: "center", gap: 4 }} onClick={() => { navigator.clipboard?.writeText(i.id); onNotify?.("Copied Idempotency-Key"); }}>
                        <IconCopy size={11} /> key
                      </button>
                    </div>
                    <span className={`badge badge-${i.status}`}>{i.status}{i.confirmed_via ? ` (${i.confirmed_via})` : ""}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="card card-pad">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10, flexWrap: "wrap", gap: 8 }}>
              <h3 style={{ fontSize: 14.5 }}>timeline</h3>
              <div className="chip-row">
                {["all", "tms", "policy", "model", "operator"].map((a) => (
                  <button key={a} className={`chip ${actorFilter === a ? "active" : ""}`} style={{ height: 24, fontSize: 11, padding: "0 8px" }} onClick={() => setActorFilter(a)}>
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
                    <span className="badge badge-no-dot">{e.actor}</span>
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
          <div className="card modal" onClick={(e) => e.stopPropagation()}>
            <h3 style={{ fontSize: 18, marginBottom: 8 }}>{confirm.title}</h3>
            <p className="dim" style={{ margin: "0 0 18px", fontSize: 13.5 }}>{confirm.body}</p>
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
              <button className="btn btn-sm" onClick={() => setConfirm(null)}>Cancel</button>
              <button className="btn btn-brand btn-sm" onClick={async () => { const fn = confirm.run; setConfirm(null); await fn(); }}>Confirm</button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
