import React from "react";
import ScrollReveal from "./ScrollReveal.jsx";

const TIMELINE = [
  { day: "Day 1 · 21 Dec", title: "Foundations & Safety First", body: "Scaffolded repo, IST date resolver (dates.py), PII tokeniser (pii.py), state machine (states.py), pure policy engine (policy.py), core Postgres schema, and initial ARCHITECTURE.md." },
  { day: "Day 2 · 22 Dec", title: "Multi-Tenancy, Crypto & Release Door", body: "Composite tenant keys, AES-256-GCM credential vault with HMAC lookup, Postgres SKIP LOCKED job queue, single outbound release door (outbound.py), and 40-round STOP race tests." },
  { day: "Day 3 · 23 Dec", title: "Executor, Agent, Eval Harness & Console API", body: "DB-enforced intents_guard trigger, write→read-back reconciliation, multilingual templates (EN/Hinglish/HI/TA), evaluation harness, Anthropic tool-use client, and Argon2id ops API." },
  { day: "Day 4 · 24 Dec", title: "CI, Frozen Sets & Address Fix", body: "GitHub Actions CI (Postgres 16 + gitleaks), React ops console, frozen evaluation sets (Frozen 1 & Frozen 2), and address street-line extraction fix reducing wrong writes to 0." },
  { day: "Day 5 · 25 Dec", title: "Real TMS Adapter, Live Deployment & Full UI", body: "Probed live CloudFront TMS sandbox, shipped HttpTms adapter, M1 discovery doc, DB connection pooling, cached HTTP clients, Neon + Render live deployment, and multi-page interactive UI." },
];

const WEEK1_METRICS = [
  ["Verified Rescue Rate", "confirmed_via='readback' AND kind <> 'rto' divided by total NDRs. Never mixes RTO or operator overrides."],
  ["Duplicate Write Count", "Target strictly 0. Enforced by intent UUID Idempotency-Key + one_open_intent_per_case partial unique index."],
  ["STOP Compliance Rate", "Target 100%. Every outbound message passes outbound.release() under FOR UPDATE case lock."],
  ["Median Time to Resolve", "Target < 2 hours (per brief). Measured in GET /api/ops/metrics summary.median_resolve_seconds."],
  ["Needs-Review Backlog", "Writes that exhausted read-back reconciliation or hit expired idempotency windows, routed to humans."],
  ["Cost per Verified Rescue", "Target < ₹10 (per kick-off call). Currently null until measured live with an Anthropic API key."],
];

export default function AboutPage({ onOpenConsole, onOpenSimulator }) {
  return (
    <div className="wrap-wide">
      <ScrollReveal>
        <div className="band-head">
          <div>
            <span className="hero-kicker" style={{ marginBottom: 8 }}>Build Story · India AI Open Round 2</span>
            <h2>5 Days, 34+ Commits, Zero Shortcuts on Safety</h2>
            <p>
              Built solo for the Forward Deployed Engineer (Build) track: turning Dellivery&apos;s manual 40-person NDR desk into a deterministic, auditable delivery rescue platform.
            </p>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn btn-accent" onClick={onOpenSimulator}>Try Live Simulator</button>
            <button className="btn" onClick={onOpenConsole}>Ops Console</button>
          </div>
        </div>
      </ScrollReveal>

      <div className="story-timeline">
        {TIMELINE.map((item, idx) => (
          <ScrollReveal key={item.day} delay={idx * 70} mode="lift">
            <div className="glass-panel panel-pad story-milestone">
              <span className="badge badge-accent">{item.day}</span>
              <h3 style={{ fontSize: 18, margin: "10px 0 6px" }}>{item.title}</h3>
              <p className="dim" style={{ margin: 0, fontSize: 13.5 }}>{item.body}</p>
            </div>
          </ScrollReveal>
        ))}
      </div>

      <ScrollReveal mode="lift">
        <div style={{ marginTop: 40 }}>
          <h2 style={{ fontSize: 24, marginBottom: 6 }}>Week-1 Production Rollout Metrics</h2>
          <p className="dim" style={{ margin: "0 0 18px", fontSize: 14 }}>
            What Dellivery&apos;s Ops Head (Ritu) should track during week 1 of a real pilot launch.
          </p>
          <div className="bento">
            {WEEK1_METRICS.map(([title, desc]) => (
              <div key={title} className="neumorph-card">
                <h3 style={{ fontSize: 15, margin: "0 0 6px" }}>{title}</h3>
                <p className="dim" style={{ margin: 0, fontSize: 13 }}>{desc}</p>
              </div>
            ))}
          </div>
        </div>
      </ScrollReveal>
    </div>
  );
}
