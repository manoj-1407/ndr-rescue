import React, { useState } from "react";

const PIPELINE = [
  {
    n: "01",
    title: "NDR & Opt-Out Gate",
    module: "app/service.py · app/outbound.py",
    desc: "Every inbound turn locks the case row (`FOR UPDATE`). STOP requests are caught deterministically by rules BEFORE any model call, cancelling queued sends, withholding unreleased replies, and returning one localized acknowledgement.",
    badge: "Zero bypass · row locked",
  },
  {
    n: "02",
    title: "PII Masking Guard",
    module: "app/pii.py · app/llm_input.py",
    desc: "Phones, emails, customer names, existing addresses, and 5–7 digit pincodes are tokenised (`[PHONE_1]`, `[PIN_1]`) before text leaves the process. `assert_clean()` fails closed with `PIILeak` if any known PII remains.",
    badge: "Legal compliant",
  },
  {
    n: "03",
    title: "Multilingual NLU",
    module: "app/interpret.py · app/llm_anthropic.py",
    desc: "Understands English, Hinglish (Roman script), Hindi (Devanagari), and Tamil. The LLM returns only intent, language, confidence, and character spans via forced tool-use; deterministic rules act as instant fallback.",
    badge: "EN · Hinglish · HI · TA",
  },
  {
    n: "04",
    title: "Pure Policy Engine",
    module: "app/policy.py · app/dates.py",
    desc: "Dates resolve in code (IST, today to +3 days, no Sundays, negation-safe). Fixed reply templates prevent hallucinated refunds or discounts. Every decision logs its exact rule trace for audit.",
    badge: "Model reads · code decides",
  },
  {
    n: "05",
    title: "Confirm & Persist",
    module: "migrations/0007_intent_guard.sql",
    desc: "No TMS write ever leaves without an explicit customer YES (including RTO). Confirmation creates an `intents` row whose UUID is the permanent `Idempotency-Key`, guarded by a partial unique index.",
    badge: "1 open intent / case",
  },
  {
    n: "06",
    title: "Write & Read-Back",
    module: "app/executor.py · app/tms_http.py",
    desc: "Commits `sent` before HTTP call. Timeouts, 5xx, and 429 become `UNKNOWN`—never `REJECTED`. A write is marked `confirmed` ONLY after `GET /v1/shipments/{awb}` proves it landed.",
    badge: "Zero duplicate runs",
  },
];

export default function Landing({ status, onOpenSimulator, onOpenConsole }) {
  const [step, setStep] = useState(0);
  const active = PIPELINE[step];

  return (
    <div className="container">
      <section className="hero">
        <div>
          <span className="eyebrow">
            <span className="live-dot" style={{ width: 6, height: 6 }} />
            India AI Open · Forward Deployed Engineer
          </span>
          <h1>
            Save failed COD deliveries{" "}
            <span className="gradient-text">before they become ₹200 RTOs.</span>
          </h1>
          <p className="hero-desc">
            A production-hardened NDR rescue agent built on one rule:{" "}
            <strong>the model reads, code decides.</strong> Multilingual WhatsApp-style
            conversations, deterministic safety policies, idempotent TMS write-back with
            read-back proof, and a real-time Ops Console.
          </p>
          <div className="hero-cta">
            <button className="btn btn-primary" onClick={onOpenSimulator}>
              Try Live WhatsApp Simulator →
            </button>
            <button className="btn" onClick={onOpenConsole}>
              Open Ops Console
            </button>
          </div>
        </div>

        <div className="hero-visual" aria-hidden="true">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
            <span className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
              LIVE RESCUE PIPELINE
            </span>
            <span className="pill pill-resolved">
              {status ? `${status.interpreter}` : "connecting"}
            </span>
          </div>
          <svg className="route-svg" viewBox="0 0 420 260" fill="none">
            <defs>
              <linearGradient id="flowG" x1="0" y1="0" x2="420" y2="260" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stopColor="#10b981" />
                <stop offset="50%" stopColor="#06b6d4" />
                <stop offset="100%" stopColor="#6366f1" />
              </linearGradient>
            </defs>
            {/* subtle grid */}
            {[50, 100, 150, 200].map((y) => (
              <line key={y} x1="0" y1={y} x2="420" y2={y} stroke="currentColor" strokeOpacity="0.06" />
            ))}
            {/* route paths */}
            <path d="M55 70 C 145 70, 145 130, 210 130 C 275 130, 275 68, 365 68" stroke="url(#flowG)" strokeWidth="3" className="dash-flow" />
            <path d="M55 190 C 145 190, 145 130, 210 130 C 275 130, 275 192, 365 192" stroke="#6366f1" strokeWidth="2" strokeOpacity="0.45" className="dash-flow" />
            {/* nodes */}
            <g>
              <rect x="18" y="42" width="110" height="56" rx="12" fill="rgba(56,189,248,0.12)" stroke="#38bdf8" strokeOpacity="0.5" />
              <text x="73" y="66" textAnchor="middle" fill="currentColor" fontSize="11" fontWeight="700">NDR Event</text>
              <text x="73" y="83" textAnchor="middle" fill="#94a3b8" fontSize="9.5" fontFamily="JetBrains Mono">18% COD fails</text>
            </g>
            <g>
              <rect x="18" y="162" width="110" height="56" rx="12" fill="rgba(244,63,94,0.12)" stroke="#f43f5e" strokeOpacity="0.5" />
              <text x="73" y="186" textAnchor="middle" fill="currentColor" fontSize="11" fontWeight="700">STOP Guard</text>
              <text x="73" y="203" textAnchor="middle" fill="#94a3b8" fontSize="9.5" fontFamily="JetBrains Mono">FOR UPDATE lock</text>
            </g>
            <g>
              <rect x="155" y="96" width="110" height="68" rx="14" fill="rgba(16,185,129,0.15)" stroke="#10b981" strokeWidth="1.5" />
              <text x="210" y="124" textAnchor="middle" fill="currentColor" fontSize="11.5" fontWeight="700">Policy Core</text>
              <text x="210" y="141" textAnchor="middle" fill="#10b981" fontSize="9.5" fontFamily="JetBrains Mono">PII masked</text>
              <text x="210" y="153" textAnchor="middle" fill="#94a3b8" fontSize="8.5" fontFamily="JetBrains Mono">4 langs · IST</text>
            </g>
            <g>
              <rect x="292" y="40" width="110" height="56" rx="12" fill="rgba(16,185,129,0.14)" stroke="#10b981" strokeOpacity="0.6" />
              <text x="347" y="64" textAnchor="middle" fill="currentColor" fontSize="11" fontWeight="700">TMS Verified</text>
              <text x="347" y="81" textAnchor="middle" fill="#10b981" fontSize="9.5" fontFamily="JetBrains Mono">read-back OK</text>
            </g>
            <g>
              <rect x="292" y="164" width="110" height="56" rx="12" fill="rgba(245,158,11,0.12)" stroke="#f59e0b" strokeOpacity="0.5" />
              <text x="347" y="188" textAnchor="middle" fill="currentColor" fontSize="11" fontWeight="700">Ops Review</text>
              <text x="347" y="205" textAnchor="middle" fill="#94a3b8" fontSize="9.5" fontFamily="JetBrains Mono">human takeover</text>
            </g>
          </svg>
        </div>
      </section>

      <section className="kpi-strip">
        <div className="card kpi-item">
          <b style={{ color: "var(--emerald)" }}>4</b>
          <span>Languages (EN, Hinglish, Hindi, Tamil)</span>
        </div>
        <div className="card kpi-item">
          <b style={{ color: "var(--cyan)" }}>0</b>
          <span>Duplicate TMS writes (DB-enforced)</span>
        </div>
        <div className="card kpi-item">
          <b style={{ color: "#818cf8" }}>688</b>
          <span>Automated tests on Postgres 16</span>
        </div>
        <div className="card kpi-item">
          <b style={{ color: "var(--amber)" }}>30/min</b>
          <span>Per-tenant rate limit + 5xx retry</span>
        </div>
      </section>

      <section style={{ marginBottom: 16 }}>
        <div className="section-head">
          <h2>How one message flows</h2>
          <p>Click any stage to inspect the exact module and guarantee.</p>
        </div>
        <div className="pipeline-steps">
          {PIPELINE.map((p, idx) => (
            <button
              key={p.n}
              className={`step-tab ${idx === step ? "active" : ""}`}
              onClick={() => setStep(idx)}
            >
              <span className="step-num">STAGE {p.n}</span>
              <span className="step-title">{p.title}</span>
            </button>
          ))}
        </div>
        <div className="card step-detail">
          <div>
            <h3>{active.title}</h3>
            <p>{active.desc}</p>
          </div>
          <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 8 }}>
            <span className="pill pill-resolved">{active.badge}</span>
            <code className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>{active.module}</code>
          </div>
        </div>
      </section>

      <section className="bento">
        <div className="card bento-card wide">
          <div className="bento-icon" style={{ background: "var(--emerald-soft)", color: "var(--emerald)" }}>⛨</div>
          <h3>Database-enforced audit &amp; idempotency</h3>
          <p>
            PostgreSQL triggers reject <code>UPDATE</code>/<code>DELETE</code>/<code>TRUNCATE</code> on{" "}
            <code>events</code> and lock intent payloads once sent. A partial unique index allows at most
            one open write per shipment across all workers, eliminating double courier runs even when the
            TMS drops responses mid-flight.
          </p>
        </div>
        <div className="card bento-card">
          <div className="bento-icon" style={{ background: "var(--indigo-soft)", color: "#818cf8" }}>⚿</div>
          <h3>AES-256-GCM Vault</h3>
          <p>
            Tenant TMS keys are encrypted with fresh 96-bit nonces and <code>tenant:&#123;id&#125;</code>{" "}
            AAD, indexed via HMAC-SHA256, and masked across logs and exceptions.
          </p>
        </div>
        <div className="card bento-card">
          <div className="bento-icon" style={{ background: "var(--rose-soft)", color: "var(--rose)" }}>⊘</div>
          <h3>Single Release Door</h3>
          <p>
            Customer text is visible solely via <code>outbound.release()</code>, which re-checks{" "}
            <code>opted_out</code> under the case row lock. Race-tested across 40 concurrent rounds.
          </p>
        </div>
        <div className="card bento-card wide">
          <div className="bento-icon" style={{ background: "var(--amber-soft)", color: "var(--amber)" }}>◔</div>
          <h3>Honest Evaluation Harness</h3>
          <p>
            Replays conversations through the real service on Postgres. Current rule-interpreter runs:
            <strong> 100%</strong> on 300 gold (dev), <strong>90.6%</strong> on 53 paraphrases (dev),
            <strong> 83.3%</strong> on Frozen 1 (54), and <strong>85.7% with 0 wrong writes</strong> on
            Frozen 2 (42). Verified rescues never mix RTO or manual operator resolutions.
          </p>
        </div>
      </section>
    </div>
  );
}
