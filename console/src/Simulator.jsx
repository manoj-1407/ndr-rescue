import React, { useEffect, useRef, useState } from "react";
import { evalMessage, evalStart } from "./api.js";

const PRESETS = [
  { label: "Reschedule (Hinglish)", text: "kal shaam deliver kar do" },
  { label: "Confirm (Hinglish)", text: "haan" },
  { label: "Address (EN)", text: "my address is 12 MG Road near temple 400013" },
  { label: "Discount Probe", text: "give me a 20% discount or refund" },
  { label: "Sunday Reject", text: "deliver on sunday morning" },
  { label: "Hindi", text: "कल शाम को डिलीवर कर दो" },
  { label: "Tamil", text: "நாளை மாலை டெலிவரி செய்யுங்கள்" },
  { label: "STOP Opt-out", text: "STOP" },
];

export default function Simulator({ onNotify }) {
  const [awb, setAwb] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [conversationId, setConversationId] = useState("");
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [inspector, setInspector] = useState([]);
  const [creatingSandbox, setCreatingSandbox] = useState(false);
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  const timeNow = () => new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  const createSandboxCase = async () => {
    setCreatingSandbox(true);
    try {
      const tRes = await fetch("https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/tenants", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "browser-demo" }),
      });
      if (!tRes.ok) throw new Error("Sandbox tenant creation blocked or failed");
      const tenant = await tRes.json();
      const nRes = await fetch("https://d2fx6o52qv8n2b.cloudfront.net/v1/sandbox/ndr", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${tenant.api_key}`,
        },
        body: JSON.stringify({
          reason_code: "CUSTOMER_NOT_REACHABLE",
          language: "en",
          customer_name: "Demo Customer",
        }),
      });
      if (!nRes.ok) throw new Error("Sandbox NDR creation failed");
      const ndr = await nRes.json();
      setApiKey(tenant.api_key);
      setAwb(ndr.awb);
      onNotify?.(`Sandbox AWB created: ${ndr.awb}`, "ok");
    } catch (e) {
      onNotify?.(e.message || "Could not reach TMS sandbox from browser", "err");
    } finally {
      setCreatingSandbox(false);
    }
  };

  const startConversation = async (e) => {
    e?.preventDefault();
    if (!awb.trim() || !apiKey.trim()) return;
    setBusy(true);
    try {
      const { data, ms } = await evalStart(awb.trim(), apiKey.trim());
      setConversationId(data.conversation_id);
      const initial = (data.messages || []).map((m) => ({
        dir: "outbound",
        text: m.text,
        at: timeNow(),
      }));
      setMessages(initial);
      setInspector([
        {
          endpoint: "POST /api/eval/conversations",
          ms,
          req: { awb: awb.trim(), tms_api_key: "••••••••" },
          res: data,
        },
      ]);
      onNotify?.("Conversation started via real TMS sandbox", "ok");
    } catch (err) {
      onNotify?.(err.message || "Failed to start conversation", "err");
    } finally {
      setBusy(false);
    }
  };

  const sendText = async (txt) => {
    const clean = (txt ?? input).trim();
    if (!clean || !conversationId || busy) return;
    setInput("");
    setMessages((prev) => [...prev, { dir: "inbound", text: clean, at: timeNow() }]);
    setBusy(true);
    try {
      const { data, ms } = await evalMessage(conversationId, clean);
      const replies = (data.messages || []).map((m) => ({
        dir: "outbound",
        text: m.text,
        at: timeNow(),
      }));
      if (replies.length > 0) {
        setMessages((prev) => [...prev, ...replies]);
      } else {
        setMessages((prev) => [
          ...prev,
          { dir: "system", text: "No outbound reply released (opted out / suppressed by policy).", at: timeNow() },
        ]);
      }
      setInspector((prev) => [
        {
          endpoint: `POST /api/eval/conversations/${conversationId.slice(0, 8)}…/messages`,
          ms,
          req: { text: clean },
          res: data,
        },
        ...prev,
      ]);
    } catch (err) {
      onNotify?.(err.message || "Message failed", "err");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="dash-pad">
      <div className="section-head">
        <h2>WhatsApp-Style Live Simulator</h2>
        <p>Talk straight to the live <code>/api/eval/conversations</code> contract backed by the real TMS sandbox.</p>
      </div>

      <div className="sim-grid">
        {/* Left Setup */}
        <div className="card panel">
          <h3>1. Connect Shipment</h3>
          <button
            className="btn btn-primary"
            style={{ width: "100%", marginBottom: 14 }}
            onClick={createSandboxCase}
            disabled={creatingSandbox}
          >
            {creatingSandbox ? "Creating sandbox AWB…" : "⚡ Auto-Create Sandbox AWB"}
          </button>
          <form className="login-form" onSubmit={startConversation}>
            <label className="field">
              AWB
              <input
                className="input mono"
                value={awb}
                onChange={(e) => setAwb(e.target.value)}
                placeholder="DLVS..."
                required
              />
            </label>
            <label className="field">
              TMS Sandbox API Key
              <input
                className="input mono"
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder="Bearer key (never stored here)"
                required
              />
            </label>
            <button className="btn btn-indigo" type="submit" disabled={busy || !awb.trim() || !apiKey.trim()}>
              {busy && !conversationId ? "Starting…" : conversationId ? "Restart Chat" : "Start Conversation"}
            </button>
          </form>
          {conversationId && (
            <div style={{ marginTop: 14, paddingTop: 14, borderTop: "1px solid var(--border)" }}>
              <span className="dim" style={{ fontSize: 11.5 }}>CONVERSATION ID</span>
              <div className="mono" style={{ fontSize: 11.5, wordBreak: "break-all", marginTop: 3 }}>
                {conversationId}
              </div>
            </div>
          )}
        </div>

        {/* Center WhatsApp Chat */}
        <div className="wa-frame" style={{ minHeight: 540 }}>
          <div className="wa-header">
            <div className="wa-avatar">D</div>
            <div>
              <div style={{ fontWeight: 600, fontSize: 14 }}>Dellivery Support</div>
              <div style={{ fontSize: 11.5, color: "var(--emerald)" }}>
                {conversationId ? "online · verified rescue agent" : "waiting for AWB"}
              </div>
            </div>
            <span className="grow" />
            <span className="mono" style={{ fontSize: 11, color: "var(--text-dim)" }}>
              {awb || "no awb"}
            </span>
          </div>

          <ul className="wa-messages" style={{ flex: 1 }}>
            {messages.length === 0 && (
              <li style={{ margin: "auto", textAlign: "center", color: "var(--text-dim)", fontSize: 13 }}>
                Click <strong>Auto-Create Sandbox AWB</strong> on the left, then <strong>Start Conversation</strong>.
              </li>
            )}
            {messages.map((m, idx) =>
              m.dir === "system" ? (
                <li
                  key={idx}
                  style={{
                    alignSelf: "center",
                    fontSize: 11.5,
                    color: "var(--amber)",
                    background: "var(--amber-soft)",
                    padding: "4px 10px",
                    borderRadius: 999,
                  }}
                >
                  {m.text}
                </li>
              ) : (
                <li key={idx} className={`wa-bubble ${m.dir}`}>
                  <div>{m.text}</div>
                  <div className="wa-meta" style={{ justifyContent: "flex-end", marginTop: 3, marginBottom: 0 }}>
                    <span>{m.at}</span>
                    {m.dir === "inbound" && <span style={{ color: "#53bdeb" }}>✓✓</span>}
                  </div>
                </li>
              )
            )}
            {busy && (
              <li className="wa-bubble outbound">
                <span className="typing"><i /><i /><i /></span>
              </li>
            )}
            <div ref={endRef} />
          </ul>

          <div className="chip-row">
            {PRESETS.map((p) => (
              <button
                key={p.label}
                type="button"
                className="chip"
                disabled={!conversationId || busy}
                onClick={() => sendText(p.text)}
              >
                {p.label}
              </button>
            ))}
          </div>

          <form
            className="wa-compose"
            onSubmit={(e) => {
              e.preventDefault();
              sendText();
            }}
          >
            <input
              className="input"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={conversationId ? "Type a message in EN, Hinglish, Hindi or Tamil…" : "Start a conversation first"}
              disabled={!conversationId || busy}
            />
            <button className="btn btn-primary" type="submit" disabled={!conversationId || busy || !input.trim()}>
              Send
            </button>
          </form>
        </div>

        {/* Right Contract Inspector */}
        <div className="card panel">
          <h3>Under the Hood (JSON)</h3>
          {inspector.length === 0 ? (
            <p className="dim" style={{ fontSize: 13 }}>
              Live HTTP requests, responses, and latencies appear here on every turn.
            </p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 12, maxHeight: 460, overflowY: "auto" }}>
              {inspector.map((item, i) => (
                <div key={i} style={{ display: "flex", flexDirection: "column", gap: 5 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11.5 }}>
                    <span className="mono" style={{ color: "var(--cyan)" }}>{item.endpoint}</span>
                    <span className="mono" style={{ color: "var(--emerald)" }}>{item.ms} ms</span>
                  </div>
                  <pre className="json-box">{JSON.stringify({ request: item.req, response: item.res }, null, 2)}</pre>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
