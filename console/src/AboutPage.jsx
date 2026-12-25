import React from "react";

const DAYS = [
  { day: "Day 1 · 21 Dec", title: "Foundations & Safety First", body: "Scaffolded repo, IST date resolver (dates.py), PII tokeniser (pii.py), 12-state machine (states.py), pure policy engine (policy.py), core Postgres schema, and ARCHITECTURE.md." },
  { day: "Day 2 · 22 Dec", title: "Multi-Tenancy, Crypto & Release Door", body: "Composite tenant FKs, AES-256-GCM credential vault with HMAC lookup, Postgres SKIP LOCKED job queue, single outbound release door (outbound.py), and 40-round STOP race tests." },
  { day: "Day 3 · 23 Dec", title: "Executor, Agent, Eval Harness & Console API", body: "DB-enforced intents_guard trigger, write→read-back reconciliation, multilingual templates, eval harness, Anthropic tool-use client, and Argon2id ops API." },
  { day: "Day 4 · 24 Dec", title: "CI, Frozen Sets & Address Fix", body: "GitHub Actions CI (Postgres 16 + gitleaks), React ops console, Frozen 1 & Frozen 2 eval sets, and address street-line extraction fix reducing wrong writes to 0." },
  { day: "Day 5 · 25 Dec", title: "Real TMS Adapter, Live Deployment & Product Shell", body: "Probed live CloudFront TMS sandbox, shipped HttpTms adapter, M1 discovery doc, DB connection pooling, cached HTTP clients, Neon + Render deployment, clean URL routing, sidebar workspace, and live Policy/Date/PII lab." },
];

const METRICS = [
  ["Verified Rescue Rate", "confirmed_via='readback' AND kind <> 'rto' over total NDRs. Never mixes RTO or manual overrides."],
  ["Duplicate Write Count", "Target strictly 0. Enforced by intent UUID Idempotency-Key + partial unique index."],
  ["STOP Compliance", "Target 100%. Every outbound reply passes outbound.release() under FOR UPDATE case lock."],
  ["Median Time to Resolve", "Target < 2 hours (per brief). Live in GET /api/ops/metrics summary.median_resolve_seconds."],
  ["Needs-Review Backlog", "Writes that exhausted read-back reconciliation or hit expired idempotency windows."],
  ["Cost per Verified Rescue", "Target < ₹10 (per kick-off call). Stays null until measured live with an Anthropic API key."],
];

export default function AboutPage({ go }) {
  return (
    <div className="workspace-content">
      <div className="page-head">
        <div>
          <h1>5-Day Build Story</h1>
          <p>Solo build for India AI Open Round 2 (Forward Deployed Engineer): turning Dellivery&apos;s manual NDR desk into an auditable rescue platform.</p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn btn-brand" onClick={() => go?.("/simulator")}>Launch Simulator</button>
          <button className="btn" onClick={() => go?.("/ops")}>Ops Console</button>
        </div>
      </div>

      <div className="story-list" style={{ marginBottom: 32 }}>
        {DAYS.map((d) => (
          <div key={d.day} className="card card-pad story-node">
            <span className="badge badge-accent">{d.day}</span>
            <h3 style={{ fontSize: 17, margin: "8px 0 5px" }}>{d.title}</h3>
            <p className="dim" style={{ margin: 0, fontSize: 13.5 }}>{d.body}</p>
          </div>
        ))}
      </div>

      <h2 style={{ fontSize: 20, marginBottom: 6 }}>Week-1 Production Rollout Metrics</h2>
      <p className="dim" style={{ margin: "0 0 16px", fontSize: 13.5 }}>What Dellivery&apos;s Ops Head should track during week 1 of a real pilot.</p>
      <div className="grid-3">
        {METRICS.map(([t, d]) => (
          <div key={t} className="card card-pad">
            <h3 style={{ fontSize: 15, marginBottom: 5 }}>{t}</h3>
            <p className="dim" style={{ margin: 0, fontSize: 13 }}>{d}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
