import React, { useState } from "react";

const STAGES = [
  {
    id: "01",
    name: "Lock & Opt-Out",
    file: "app/outbound.py · app/service.py",
    badge: "FOR UPDATE lock",
    text: "Every inbound turn acquires a row lock on the case first. STOP is detected deterministically before any model call: queued messages are cancelled, unreleased replies are withheld, and one localized acknowledgement is released once.",
  },
  {
    id: "02",
    name: "PII Tokeniser",
    file: "app/pii.py · app/llm_input.py",
    badge: "Fail-closed guard",
    text: "Phones, emails, names, existing addresses, and 5–7 digit pincodes are replaced with tokens before text leaves the process. assert_clean() raises PIILeak if any known identifier remains in the prompt.",
  },
  {
    id: "03",
    name: "Multilingual NLU",
    file: "app/interpret.py · app/llm_anthropic.py",
    badge: "EN · Hinglish · HI · TA",
    text: "FallbackInterpreter runs the tool-use LLM client behind the PII guard and falls back to deterministic rules when no key is set or the API fails. The model never emits dates, TMS payloads, or customer-facing replies.",
  },
  {
    id: "04",
    name: "Policy & Dates",
    file: "app/policy.py · app/dates.py",
    badge: "Pure function",
    text: "Dates resolve in IST (today to +3 days, no Sundays, negation-safe). Fixed reply templates prevent refund or discount promises. Every decision records its exact rule ID and check trace.",
  },
  {
    id: "05",
    name: "Intent Guard",
    file: "migrations/0007_intent_guard.sql",
    badge: "DB trigger enforced",
    text: "No TMS write happens before explicit customer confirmation (including RTO). Confirmation writes an immutable intent row whose UUID is the permanent Idempotency-Key. A partial unique index enforces 1 open intent per case.",
  },
  {
    id: "06",
    name: "Write & Verify",
    file: "app/executor.py · app/tms_http.py",
    badge: "Read-back proof",
    text: "Status 'sent' commits before HTTP POST. Timeouts, 5xx, and 429 become UNKNOWN—never REJECTED. Only a GET /v1/shipments/{awb} read-back returning PRESENT marks the rescue verified.",
  },
];

const LEDGER = [
  { t: "00:00.1", label: "GET /v1/ndr?awb=DLVS9B…", pill: "badge-info", state: "NDR open" },
  { t: "00:00.3", label: "PII guard masked 2 tokens", pill: "badge", state: "clean" },
  { t: "00:00.4", label: "policy: R10_propose_reschedule", pill: "badge-accent", state: "confirming" },
  { t: "00:04.1", label: "customer: \"haan\"", pill: "badge-info", state: "yes" },
  { t: "00:04.2", label: "POST /reattempt + Idempotency-Key", pill: "badge-warn", state: "sent" },
  { t: "00:04.5", label: "read-back PRESENT · confirmed", pill: "badge-ok", state: "resolved" },
];

export default function Landing({ status, onOpenSimulator, onOpenConsole, onOpenEval }) {
  const [stage, setStage] = useState(0);
  const [orders, setOrders] = useState(100000);
  const [ndrPct, setNdrPct] = useState(18);
  const [rtoPct, setRtoPct] = useState(31);
  const [rtoCost, setRtoCost] = useState(175);
  const targetRto = Math.max(10, rtoPct - 7); // brief: 31% -> below 24%

  const monthlyNdrs = Math.round((orders * ndrPct) / 100);
  const rescuedShipments = Math.round((monthlyNdrs * (rtoPct - targetRto)) / 100);
  const monthlySavedInr = rescuedShipments * rtoCost;
  const savedLakhs = (monthlySavedInr / 100000).toFixed(2);
  const active = STAGES[stage];

  return (
    <div className="wrap">
      {/* HERO */}
      <section className="hero">
        <div>
          <div className="hero-kicker">
            <span>●</span> India AI Open · Round 2 · Forward Deployed Engineer
          </div>
          <h1>
            Recover failed COD orders{" "}
            <span className="serif">before</span> they become RTOs.
          </h1>
          <p className="hero-sub">
            Dellivery loses ₹150–₹200 every time a failed cash-on-delivery shipment returns to
            origin. NDR Rescue pairs multilingual WhatsApp conversations with deterministic policy,
            PostgreSQL-enforced idempotency, and verified TMS read-back.
          </p>
          <div className="hero-actions">
            <button className="btn btn-ink btn-lg" onClick={onOpenSimulator}>
              Open Live WhatsApp Simulator →
            </button>
            <button className="btn btn-lg" onClick={onOpenConsole}>
              Ops Console
            </button>
            <button className="btn btn-lg" onClick={onOpenEval}>
              Eval Benchmarks
            </button>
          </div>
        </div>

        <div className="ledger-card">
          <div className="ledger-head">
            <span className="ledger-dots"><i /><i /><i /></span>
            <span>execution trace · immutable ledger</span>
            <span style={{ color: "var(--ok)" }}>
              {status ? status.interpreter : "live"}
            </span>
          </div>
          <div className="ledger-body">
            {LEDGER.map((row) => (
              <div key={row.t} className="ledger-row">
                <span className="ledger-step">{row.t}</span>
                <span className="mono" style={{ fontSize: 11.5 }}>{row.label}</span>
                <span className={`badge ${row.pill}`}>{row.state}</span>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* STATS */}
      <section className="stats-bar">
        <div className="stat-cell">
          <b className="tnum">688</b>
          <span>Automated tests on Postgres 16 (CI green)</span>
        </div>
        <div className="stat-cell">
          <b className="tnum" style={{ color: "var(--ok)" }}>0</b>
          <span>Duplicate TMS writes or writes before yes</span>
        </div>
        <div className="stat-cell">
          <b className="tnum">4</b>
          <span>Languages: EN, Hinglish, Hindi, Tamil</span>
        </div>
        <div className="stat-cell">
          <b className="tnum" style={{ color: "var(--accent)" }}>30/m</b>
          <span>Per-tenant rate limit + 5xx retry</span>
        </div>
      </section>

      {/* INTERACTIVE ROI CALCULATOR */}
      <section className="band">
        <div className="band-head">
          <div>
            <h2>Pilot ROI &amp; Unit Economics</h2>
            <p>
              Modelled from the Dellivery brief (18% first-attempt COD NDR, 31% → &lt;24% RTO target,
              ₹150–₹200 per RTO, &lt;₹10/rescue target for finance sign-off).
            </p>
          </div>
        </div>
        <div className="roi-grid">
          <div className="panel panel-pad">
            <div className="slider-row">
              <div className="slider-label">
                <span>Monthly COD Shipments</span>
                <strong>{orders.toLocaleString("en-IN")}</strong>
              </div>
              <input className="range" type="range" min="10000" max="500000" step="10000" value={orders} onChange={(e) => setOrders(Number(e.target.value))} />
            </div>
            <div className="slider-row">
              <div className="slider-label">
                <span>First-Attempt NDR Rate</span>
                <strong>{ndrPct}%</strong>
              </div>
              <input className="range" type="range" min="8" max="30" value={ndrPct} onChange={(e) => setNdrPct(Number(e.target.value))} />
            </div>
            <div className="slider-row">
              <div className="slider-label">
                <span>Current RTO Rate on NDRs</span>
                <strong>{rtoPct}%</strong>
              </div>
              <input className="range" type="range" min="18" max="45" value={rtoPct} onChange={(e) => setRtoPct(Number(e.target.value))} />
            </div>
            <div className="slider-row">
              <div className="slider-label">
                <span>Freight Cost per RTO</span>
                <strong>₹{rtoCost}</strong>
              </div>
              <input className="range" type="range" min="120" max="260" step="5" value={rtoCost} onChange={(e) => setRtoCost(Number(e.target.value))} />
            </div>
          </div>

          <div className="roi-output">
            <div>
              <span className="mono" style={{ fontSize: 11, textTransform: "uppercase", letterSpacing: "0.08em", opacity: 0.7 }}>
                Projected Monthly Freight Saved (7-pt RTO drop)
              </span>
              <div className="roi-big tnum">₹{savedLakhs} L</div>
              <div style={{ fontSize: 13, opacity: 0.78 }}>
                ₹{monthlySavedInr.toLocaleString("en-IN")} saved across {rescuedShipments.toLocaleString("en-IN")} rescued shipments per month.
              </div>
            </div>
            <div className="roi-metrics">
              <div>
                <b>{monthlyNdrs.toLocaleString("en-IN")}</b>
                <span>Monthly NDR events</span>
              </div>
              <div>
                <b>{rtoPct}% → {targetRto}%</b>
                <span>Target RTO shift</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ARCHITECTURE */}
      <section className="band">
        <div className="band-head">
          <div>
            <h2>The model reads, code decides.</h2>
            <p>Select any stage to inspect the module, concurrency rule, and failure guarantee.</p>
          </div>
        </div>
        <div className="arch-tabs">
          {STAGES.map((s, i) => (
            <button key={s.id} className={`arch-tab ${i === stage ? "active" : ""}`} onClick={() => setStage(i)}>
              <small>STAGE {s.id}</small>
              <strong>{s.name}</strong>
            </button>
          ))}
        </div>
        <div className="panel panel-pad" style={{ display: "flex", justifyContent: "space-between", gap: 24, flexWrap: "wrap", alignItems: "flex-start" }}>
          <div style={{ maxWidth: 680 }}>
            <h3 style={{ fontSize: 19, marginBottom: 6 }}>{active.name}</h3>
            <p style={{ margin: 0, color: "var(--ink-2)" }}>{active.text}</p>
          </div>
          <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 8 }}>
            <span className="badge badge-ok">{active.badge}</span>
            <code className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>{active.file}</code>
          </div>
        </div>
      </section>

      {/* ENGINEERING BENTO */}
      <section className="band" style={{ borderBottom: "none" }}>
        <div className="band-head">
          <div>
            <h2>Built for flaky networks and legal audits.</h2>
            <p>Real guarantees enforced in PostgreSQL, not just prompt instructions.</p>
          </div>
        </div>
        <div className="bento">
          <div className="panel bento-box span2">
            <span className="bento-kicker">Database Invariants · migrations/0001–0009</span>
            <h3>Append-only audit log &amp; immutable write intents</h3>
            <p>
              Triggers reject <code>UPDATE</code>, <code>DELETE</code>, and <code>TRUNCATE</code> on{" "}
              <code>events</code>, lock intent payloads once sent, and require{" "}
              <code>confirmed_via</code> (<code>readback</code> vs <code>operator</code>). A partial
              unique index guarantees at most one open TMS write per shipment across all workers.
            </p>
          </div>
          <div className="panel bento-box">
            <span className="bento-kicker">Security · app/crypto.py</span>
            <h3>AES-256-GCM Credential Vault</h3>
            <p>
              Tenant API keys are encrypted with fresh 96-bit nonces and <code>tenant:&#123;id&#125;</code>{" "}
              AAD, indexed via HMAC-SHA256, and masked in repr/logs.
            </p>
          </div>
          <div className="panel bento-box">
            <span className="bento-kicker">Compliance · app/outbound.py</span>
            <h3>Single Release Door</h3>
            <p>
              Every outbound message passes through <code>outbound.release()</code> under a row lock,
              withholding pending text immediately after STOP commits.
            </p>
          </div>
          <div className="panel bento-box span2">
            <span className="bento-kicker">Evaluation · app/evalharness.py</span>
            <h3>Honest, non-inflated metrics</h3>
            <p>
              Verified rescues never count RTO confirmations or manual operator resolutions.
              Development sets and frozen sets are reported separately, and model cost stays{" "}
              <code>null</code> until measured with a live Anthropic key.
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
