import React, { useState } from "react";

const STATE_MACHINE = [
  { s: "detected", next: ["contacted", "escalated", "opted_out"], note: "NDR ingested from TMS; no outbound message released yet." },
  { s: "contacted", next: ["collecting", "reminded", "opted_out", "closed", "escalated"], note: "Initial localized outreach sent." },
  { s: "reminded", next: ["collecting", "escalated", "opted_out", "closed"], note: "One reminder sent after silence wait." },
  { s: "collecting", next: ["confirming", "opted_out", "closed", "escalated"], note: "Gathering valid IST slot, address + pincode, prepaid, or RTO request." },
  { s: "confirming", next: ["write_pending", "collecting", "opted_out", "closed", "escalated"], note: "Restated proposal shown; waiting for explicit customer yes." },
  { s: "write_pending", next: ["resolved", "rto_confirmed", "uncertain", "collecting", "confirming", "escalated"], note: "Intent row created with UUID Idempotency-Key; TMS write in flight." },
  { s: "uncertain", next: ["resolved", "rto_confirmed", "write_pending", "escalated"], note: "Write response lost/5xx/429. Read-back required before any retry." },
  { s: "escalated", next: ["resolved", "rto_confirmed", "closed"], note: "Human operator owns the case; agent stays silent." },
  { s: "resolved", next: [], note: "Terminal: verified rescue confirmed by TMS read-back (or operator)." },
  { s: "rto_confirmed", next: [], note: "Terminal: explicit-consent return to origin verified." },
  { s: "closed", next: [], note: "Terminal: closed on abuse or by operator." },
  { s: "opted_out", next: [], note: "Terminal: customer said STOP; never messaged again." },
];

const MODULES = [
  ["app/service.py", "Turn orchestrator: short DB transactions, lock → interpret → policy → execute → release."],
  ["app/policy.py", "Pure deterministic rules engine returning Decision + rule trace."],
  ["app/dates.py", "IST date & slot resolver (today to +3 days, no Sundays, negation-safe)."],
  ["app/executor.py", "Write-then-read-back reconciliation lifecycle for flaky TMS calls."],
  ["app/tms_http.py", "Real Dellivery TMS HTTP adapter (30/min limit, 5xx retry, Idempotency-Key)."],
  ["app/outbound.py", "Single release door enforcing STOP consent under FOR UPDATE lock."],
  ["app/jobs.py + worker.py", "PostgreSQL SKIP LOCKED job queue with leases and fencing tokens."],
  ["app/crypto.py", "AES-256-GCM keyring, HMAC lookup, Secret wrapper."],
];

export default function ArchPage() {
  const [picked, setPicked] = useState(STATE_MACHINE[5]);

  return (
    <div className="wrap-wide">
      <div className="band-head">
        <div>
          <span className="hero-kicker" style={{ marginBottom: 8 }}>System Design &amp; Trade-offs</span>
          <h2>Modular Monolith on PostgreSQL 16</h2>
          <p>
            No Redis, no Kafka, no microservices. State changes and follow-up job enqueues commit in a single ACID transaction.
          </p>
        </div>
      </div>

      {/* Interactive State Machine */}
      <div className="panel panel-pad" style={{ marginBottom: 20 }}>
        <h3 style={{ fontSize: 16, marginBottom: 12 }}>Interactive Case State Machine (12 states)</h3>
        <div className="chip-grid" style={{ marginBottom: 16 }}>
          {STATE_MACHINE.map((st) => (
            <button
              key={st.s}
              className={`chip ${picked.s === st.s ? "active" : ""}`}
              onClick={() => setPicked(st)}
            >
              {st.s}
            </button>
          ))}
        </div>
        <div style={{ padding: 16, borderRadius: 10, background: "var(--surface-2)", border: "1px solid var(--border)" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 6, flexWrap: "wrap" }}>
            <span className={`badge badge-${picked.s}`}>{picked.s}</span>
            <span className="dim" style={{ fontSize: 12.5 }}>
              {picked.next.length === 0 ? "Terminal state (no outgoing edges)" : "Allowed transitions →"}
            </span>
            {picked.next.map((n) => (
              <button key={n} className="chip" style={{ padding: "2px 8px", fontSize: 11 }} onClick={() => setPicked(STATE_MACHINE.find((x) => x.s === n))}>
                {n}
              </button>
            ))}
          </div>
          <p style={{ margin: 0, fontSize: 13.5, color: "var(--ink-2)" }}>{picked.note}</p>
        </div>
      </div>

      {/* Module Map */}
      <div className="panel" style={{ overflow: "hidden" }}>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Module</th>
                <th>Responsibility</th>
              </tr>
            </thead>
            <tbody>
              {MODULES.map(([file, desc]) => (
                <tr key={file} style={{ cursor: "default" }}>
                  <td className="mono" style={{ fontWeight: 600, whiteSpace: "nowrap" }}>{file}</td>
                  <td style={{ color: "var(--ink-2)" }}>{desc}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
