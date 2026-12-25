import React from "react";
import { IconCopy } from "./Icons.jsx";

const GROUPS = [
  {
    title: "Evaluator Contract (fixed by brief)",
    items: [
      {
        method: "POST",
        path: "/api/eval/conversations",
        desc: "Starts a conversation for an AWB by reading it from the TMS sandbox with the supplied key.",
        curl: (o) => `curl -sS -X POST ${o}/api/eval/conversations \\\n  -H "Content-Type: application/json" \\\n  -d '{"awb":"DLVS...","tms_api_key":"YOUR_SANDBOX_KEY"}'`,
      },
      {
        method: "POST",
        path: "/api/eval/conversations/{id}/messages",
        desc: "Delivers one customer message, runs policy + any TMS write-back + read-back, and returns released replies.",
        curl: (o) => `curl -sS -X POST ${o}/api/eval/conversations/{ID}/messages \\\n  -H "Content-Type: application/json" \\\n  -d '{"text":"tomorrow evening"}'`,
      },
    ],
  },
  {
    title: "Playground, Observability & Ops",
    items: [
      { method: "POST", path: "/api/playground/inspect", desc: "Runs real PII tokeniser, IST date resolver, opt-out check & RuleInterpreter (no DB).", curl: (o) => `curl -sS -X POST ${o}/api/playground/inspect -H "Content-Type: application/json" -d '{"text":"kal shaam 9876543210"}'` },
      { method: "GET", path: "/api/templates", desc: "Returns all fixed customer reply templates in EN, Hinglish, Hindi & Tamil.", curl: (o) => `curl -sS ${o}/api/templates` },
      { method: "GET", path: "/api/eval-summary", desc: "Returns committed frozen evaluation metrics from eval/*.result.json.", curl: (o) => `curl -sS ${o}/api/eval-summary` },
      { method: "POST", path: "/api/webhooks/tms", desc: "Receives ndr.created webhook events (optional HMAC via TMS_WEBHOOK_SECRET).", curl: (o) => `curl -sS -X POST ${o}/api/webhooks/tms -H "Content-Type: application/json" -H "X-TMS-Tenant-Key: YOUR_KEY" -d '{"event":"ndr.created","data":{"awb":"DLVS1","reason_code":"ADDRESS_ISSUE"}}'` },
      { method: "POST", path: "/api/ops/poll", desc: "Operator-authenticated paginated poll of GET /v1/ndr?status=open.", curl: (o) => `curl -sS -X POST "${o}/api/ops/poll?max_pages=1&per_page=25" -b "ops_session=COOKIE"` },
      { method: "PUT", path: "/api/ops/brands", desc: "G2 per-brand config (tone, allowed_actions, languages) scoped to tenant.", curl: (o) => `curl -sS -X PUT ${o}/api/ops/brands -H "Content-Type: application/json" -b "ops_session=COOKIE" -d '{"brand":"Wakefit","tone":"formal","allowed_actions":["reattempt","prepaid"],"languages":["en","hi"]}'` },
      { method: "GET", path: "/healthz", desc: "Liveness & unset client configuration variable names (never secrets).", curl: (o) => `curl -sS ${o}/healthz` },
    ],
  },
];

export default function ApiDocsPage({ onNotify }) {
  const origin = window.location.origin;
  return (
    <div className="workspace-content">
      <div className="page-head">
        <div>
          <h1>API Reference</h1>
          <p>Live endpoints and copyable cURL commands for testing this deployment.</p>
        </div>
      </div>

      {GROUPS.map((g) => (
        <div key={g.title} style={{ marginBottom: 24 }}>
          <h3 style={{ fontSize: 15, marginBottom: 12 }}>{g.title}</h3>
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {g.items.map((ep) => {
              const cmd = ep.curl(origin);
              return (
                <div key={ep.path} className="card card-pad">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 6 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <span className={`badge badge-no-dot ${ep.method === "POST" ? "badge-accent" : "badge-ok"}`}>{ep.method}</span>
                      <code style={{ fontWeight: 600, fontSize: 13 }}>{ep.path}</code>
                    </div>
                    <button className="btn btn-sm" onClick={() => { navigator.clipboard?.writeText(cmd); onNotify?.("Copied cURL", "ok"); }}>
                      <IconCopy size={13} /> Copy
                    </button>
                  </div>
                  <p className="dim" style={{ margin: "0 0 10px", fontSize: 13 }}>{ep.desc}</p>
                  <pre className="code-box">{cmd}</pre>
                </div>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}
