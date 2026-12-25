import React from "react";

const ENDPOINTS = [
  {
    group: "Evaluator Contract (fixed by brief)",
    items: [
      {
        method: "POST",
        path: "/api/eval/conversations",
        desc: "Starts a conversation for an AWB by reading it from the TMS sandbox with the supplied key.",
        curl: `curl -sS -X POST ${window.location.origin}/api/eval/conversations \\
  -H "Content-Type: application/json" \\
  -d '{"awb":"DLVS...","tms_api_key":"YOUR_SANDBOX_KEY"}'`,
      },
      {
        method: "POST",
        path: "/api/eval/conversations/{id}/messages",
        desc: "Sends one customer message, runs policy + any TMS write-back + read-back, and returns released replies.",
        curl: `curl -sS -X POST ${window.location.origin}/api/eval/conversations/{ID}/messages \\
  -H "Content-Type: application/json" \\
  -d '{"text":"tomorrow evening"}'`,
      },
    ],
  },
  {
    group: "Ops & Observability",
    items: [
      {
        method: "GET",
        path: "/healthz",
        desc: "Returns service liveness and any unset client config variable names (never values).",
        curl: `curl -sS ${window.location.origin}/healthz`,
      },
      {
        method: "GET",
        path: "/api/status",
        desc: "Non-sensitive runtime summary (interpreter mode, worker mode, supported languages).",
        curl: `curl -sS ${window.location.origin}/api/status`,
      },
      {
        method: "GET",
        path: "/api/eval-summary",
        desc: "Returns the real committed frozen evaluation JSON metrics from eval/*.result.json.",
        curl: `curl -sS ${window.location.origin}/api/eval-summary`,
      },
    ],
  },
];

export default function ApiDocsPage({ onNotify }) {
  return (
    <div className="wrap-wide">
      <div className="band-head">
        <div>
          <span className="hero-kicker" style={{ marginBottom: 8 }}>HTTP Reference</span>
          <h2>API Endpoints &amp; Contracts</h2>
          <p>Copyable commands for testing the live deployment directly.</p>
        </div>
      </div>

      {ENDPOINTS.map((grp) => (
        <div key={grp.group} style={{ marginBottom: 24 }}>
          <h3 style={{ fontSize: 16, marginBottom: 12 }}>{grp.group}</h3>
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {grp.items.map((ep) => (
              <div key={ep.path} className="panel panel-pad">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 6 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <span className={`badge ${ep.method === "POST" ? "badge-accent" : "badge-ok"}`}>{ep.method}</span>
                    <code className="mono" style={{ fontSize: 13.5, fontWeight: 600 }}>{ep.path}</code>
                  </div>
                  <button
                    className="btn btn-sm"
                    onClick={() => { navigator.clipboard?.writeText(ep.curl); onNotify?.("Copied cURL"); }}
                  >
                    Copy cURL
                  </button>
                </div>
                <p className="dim" style={{ margin: "0 0 10px", fontSize: 13 }}>{ep.desc}</p>
                <pre className="code-box">{ep.curl}</pre>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
