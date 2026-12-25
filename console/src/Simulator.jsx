import React, { useEffect, useRef, useState } from "react";
import { evalMessage, evalStart } from "./api.js";

const QUICK = [
  { label: "Hinglish reschedule", text: "kal shaam deliver kar do" },
  { label: "Confirm yes", text: "haan" },
  { label: "Address + pin", text: "my address is 12 MG Road near temple 400013" },
  { label: "Ask discount", text: "give me a 20% discount or refund" },
  { label: "Sunday", text: "deliver on sunday morning" },
  { label: "Hindi", text: "कल शाम को डिलीवर कर दो" },
  { label: "Tamil", text: "நாளை மாலை டெலிவரி செய்யுங்கள்" },
  { label: "STOP", text: "STOP" },
];

export default function Simulator({ onNotify }) {
  const [awb, setAwb] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [cid, setCid] = useState("");
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [creating, setCreating] = useState(false);
  const [trace, setTrace] = useState([]);
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  const now = () => new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  const autoCreate = async () => {
    setCreating(true);
    try {
      const tRes = await fetch("https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "browser-demo" }),
      });
      if (!tRes.ok) throw new Error("Could not create sandbox tenant");
      const tenant = await tRes.json();
      const nRes = await fetch("https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/ndr", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${tenant.api_key}` },
        body: JSON.stringify({ reason_code: "CUSTOMER_NOT_REACHABLE", language: "en", customer_name: "Demo User" }),
      });
      if (!nRes.ok) throw new Error("Could not create sandbox NDR");
      const ndr = await nRes.json();
      setApiKey(tenant.api_key);
      setAwb(ndr.awb);
      onNotify?.(`Ready: ${ndr.awb}`, "ok");
    } catch (e) {
      onNotify?.(e.message || "Sandbox unreachable", "err");
    } finally {
      setCreating(false);
    }
  };

  const start = async (e) => {
    e?.preventDefault();
    if (!awb.trim() || !apiKey.trim()) return;
    setBusy(true);
    try {
      const { data, ms } = await evalStart(awb.trim(), apiKey.trim());
      setCid(data.conversation_id);
      setMessages((data.messages || []).map((m) => ({ dir: "outbound", text: m.text, at: now() })));
      setTrace([{ path: "POST /api/eval/conversations", ms, req: { awb: awb.trim(), tms_api_key: "••••••" }, res: data }]);
      onNotify?.("Live session started", "ok");
    } catch (err) {
      onNotify?.(err.message, "err");
    } finally {
      setBusy(false);
    }
  };

  const send = async (text) => {
    const clean = (text ?? input).trim();
    if (!clean || !cid || busy) return;
    setInput("");
    setMessages((prev) => [...prev, { dir: "inbound", text: clean, at: now() }]);
    setBusy(true);
    try {
      const { data, ms } = await evalMessage(cid, clean);
      const out = (data.messages || []).map((m) => ({ dir: "outbound", text: m.text, at: now() }));
      setMessages((prev) => [
        ...prev,
        ...(out.length ? out : [{ dir: "sys", text: "Suppressed by policy / opted out", at: now() }]),
      ]);
      setTrace((prev) => [
        { path: `POST /api/eval/conversations/${cid.slice(0, 8)}…/messages`, ms, req: { text: clean }, res: data },
        ...prev,
      ]);
    } catch (err) {
      onNotify?.(err.message, "err");
    } finally {
      setBusy(false);
    }
  };

  const copyCurl = () => {
    const cmd = `curl -sS -X POST ${window.location.origin}/api/eval/conversations -H "Content-Type: application/json" -d '{"awb":"${awb || "YOUR_AWB"}","tms_api_key":"YOUR_KEY"}'`;
    navigator.clipboard?.writeText(cmd);
    onNotify?.("Copied cURL command", "ok");
  };

  return (
    <div className="wrap-wide">
      <div className="band-head">
        <div>
          <span className="hero-kicker" style={{ marginBottom: 8 }}>Interactive Sandbox</span>
          <h2>Live WhatsApp Simulator</h2>
          <p>Exercises the exact <code>/api/eval/conversations</code> endpoints against the live Dellivery TMS sandbox.</p>
        </div>
        <button className="btn btn-sm" onClick={copyCurl}>Copy cURL</button>
      </div>

      <div className="sim-layout">
        {/* Setup Column */}
        <div className="panel panel-pad">
          <h3 style={{ fontSize: 15, marginBottom: 12 }}>Shipment Connection</h3>
          <button className="btn btn-accent" style={{ width: "100%", marginBottom: 14 }} onClick={autoCreate} disabled={creating}>
            {creating ? "Provisioning…" : "Auto-Create Sandbox AWB"}
          </button>
          <form onSubmit={start} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <label className="field">
              AWB Number
              <input className="input mono" value={awb} onChange={(e) => setAwb(e.target.value)} placeholder="DLVS..." required />
            </label>
            <label className="field">
              TMS API Key
              <input className="input mono" type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} placeholder="Bearer key" required />
            </label>
            <button className="btn btn-ink" type="submit" disabled={busy || !awb.trim() || !apiKey.trim()}>
              {busy && !cid ? "Connecting…" : cid ? "Restart Session" : "Start Conversation"}
            </button>
          </form>

          <div style={{ marginTop: 18, paddingTop: 16, borderTop: "1px solid var(--border)" }}>
            <span className="bento-kicker" style={{ display: "block", marginBottom: 8 }}>Quick Prompts</span>
            <div className="chip-grid">
              {QUICK.map((q) => (
                <button key={q.label} className="chip" disabled={!cid || busy} onClick={() => send(q.text)}>
                  {q.label}
                </button>
              ))}
            </div>
          </div>

          {cid && (
            <div style={{ marginTop: 16, paddingTop: 14, borderTop: "1px solid var(--border)" }}>
              <span className="bento-kicker">Session ID</span>
              <div className="mono" style={{ fontSize: 10.5, wordBreak: "break-all", color: "var(--ink-3)", marginTop: 4 }}>{cid}</div>
            </div>
          )}
        </div>

        {/* Phone Frame */}
        <div className="phone-frame">
          <div className="phone-notch">
            <span>{now()}</span>
            <span>5G · 100%</span>
          </div>
          <div className="wa-bar">
            <div className="wa-ava">D</div>
            <div>
              <div style={{ fontWeight: 600, fontSize: 13.5 }}>Dellivery NDR Desk</div>
              <div style={{ fontSize: 11, opacity: 0.85 }}>{cid ? "online · verified agent" : "ready to connect"}</div>
            </div>
          </div>
          <ul className="wa-feed">
            {messages.length === 0 && (
              <li style={{ margin: "auto", textAlign: "center", fontSize: 12.5, opacity: 0.65, padding: 20 }}>
                Create a sandbox AWB on the left and press <strong>Start Conversation</strong>.
              </li>
            )}
            {messages.map((m, i) =>
              m.dir === "sys" ? (
                <li key={i} style={{ alignSelf: "center", fontSize: 11, padding: "4px 10px", borderRadius: 99, background: "var(--warn-soft)", color: "var(--warn)" }}>
                  {m.text}
                </li>
              ) : (
                <li key={i} className={`msg ${m.dir}`}>
                  <div>{m.text}</div>
                  <div className="msg-meta">
                    <span />
                    <span>{m.at}{m.dir === "inbound" ? " ✓✓" : ""}</span>
                  </div>
                </li>
              )
            )}
            {busy && (
              <li className="msg outbound">
                <span className="typing"><i /><i /><i /></span>
              </li>
            )}
            <div ref={endRef} />
          </ul>
          <form className="msg-compose" onSubmit={(e) => { e.preventDefault(); send(); }}>
            <input
              className="input"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={cid ? "Type in EN, Hinglish, HI, TA…" : "Start session first"}
              disabled={!cid || busy}
            />
            <button className="btn btn-ink btn-sm" style={{ borderRadius: 999, height: 36, padding: "0 14px" }} type="submit" disabled={!cid || busy || !input.trim()}>
              Send
            </button>
          </form>
        </div>

        {/* Inspector Column */}
        <div className="panel panel-pad">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
            <h3 style={{ fontSize: 15 }}>API Contract Inspector</h3>
            {trace.length > 0 && <span className="badge badge-ok">{trace.length} calls</span>}
          </div>
          {trace.length === 0 ? (
            <p className="dim" style={{ fontSize: 13 }}>Every request, response JSON, and round-trip latency appears here live.</p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 12, maxHeight: 540, overflowY: "auto" }}>
              {trace.map((item, i) => (
                <div key={i}>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, marginBottom: 5 }}>
                    <span className="mono" style={{ color: "var(--accent)", fontWeight: 600 }}>{item.path}</span>
                    <span className="mono" style={{ color: "var(--ok)" }}>{item.ms} ms</span>
                  </div>
                  <pre className="code-box">{JSON.stringify({ request: item.req, response: item.res }, null, 2)}</pre>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
