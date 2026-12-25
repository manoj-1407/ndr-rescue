import React, { useEffect, useState } from "react";
import { fetchTemplates, inspectMessage } from "./api.js";
import { IconFlask, IconGlobe, IconShield } from "./Icons.jsx";

const SAMPLES = [
  "kal shaam phone 9876543210 pe call mat karna, deliver kar do",
  "My new address is Flat 302, Shanti Apartments, near SBI ATM, 560038",
  "I won't be home tomorrow, deliver day after afternoon",
  "deliver on sunday morning",
  "STOP messaging me",
  "நாளை மாலை டெலிவரி செய்யுங்கள்",
  "कल दोपहर भेज दो, email rahul@example.com",
  "give me 20% discount or refund",
];

export default function PlaygroundPage() {
  const [text, setText] = useState(SAMPLES[0]);
  const [res, setRes] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [tpls, setTpls] = useState(null);
  const [lang, setLang] = useState("en");

  const runInspect = async (val) => {
    const q = (val ?? text).trim();
    if (!q) return;
    setLoading(true);
    setErr("");
    try {
      const d = await inspectMessage(q);
      setRes(d);
    } catch (e) {
      setErr(e.message || "Could not run Python inspector");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    runInspect(SAMPLES[0]);
    fetchTemplates().then(setTpls).catch(() => setTpls(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="workspace-content">
      <div className="page-head">
        <div>
          <h1>Date, PII &amp; Policy Lab</h1>
          <p>
            Runs the <strong>actual Python backend</strong> (<code>app/pii.py</code>, <code>app/dates.py</code>, <code>app/policy.py</code>, <code>app/interpret.py</code>) on any sentence—no database write, no LLM call.
          </p>
        </div>
        <span className="badge badge-ok">Live backend execution</span>
      </div>

      {/* Live Inspector */}
      <div className="card card-pad" style={{ marginBottom: 22 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12 }}>
          <span className="feature-icon ok" style={{ marginBottom: 0, width: 30, height: 30 }}><IconFlask size={15} /></span>
          <h3 style={{ fontSize: 16 }}>Test any customer message</h3>
        </div>
        <div className="chip-row" style={{ marginBottom: 12 }}>
          {SAMPLES.map((s) => (
            <button
              key={s}
              className={`chip ${text === s ? "active" : ""}`}
              onClick={() => { setText(s); runInspect(s); }}
            >
              {s.length > 34 ? `${s.slice(0, 34)}…` : s}
            </button>
          ))}
        </div>
        <form
          onSubmit={(e) => { e.preventDefault(); runInspect(); }}
          style={{ display: "flex", gap: 10, marginBottom: 16, flexWrap: "wrap" }}
        >
          <input
            className="input"
            style={{ flex: 1, minWidth: 240 }}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Try English, Hinglish, Hindi or Tamil with a phone/pincode/date…"
          />
          <button className="btn btn-brand" type="submit" disabled={loading || !text.trim()}>
            {loading ? "Inspecting…" : "Run Inspector"}
          </button>
        </form>

        {err && <div className="alert-err" style={{ marginBottom: 12 }}>{err}</div>}

        {res && (
          <div className="grid-3">
            <div className="card card-pad" style={{ background: "var(--surface-2)" }}>
              <div className="dim" style={{ fontSize: 11.5, fontWeight: 600, textTransform: "uppercase", marginBottom: 8 }}>1. PII Redaction</div>
              <div style={{ marginBottom: 8 }}>
                <span className={`badge ${res.pii.redacted_count > 0 ? "badge-ok" : ""}`}>
                  {res.pii.redacted_count} token{res.pii.redacted_count === 1 ? "" : "s"} masked
                </span>
                {res.pii.token_kinds.map((k) => (
                  <span key={k} className="badge badge-no-dot" style={{ marginLeft: 5 }}>{k}</span>
                ))}
              </div>
              <div className="code-box" style={{ fontSize: 11.5 }}>{res.pii.masked_text}</div>
            </div>

            <div className="card card-pad" style={{ background: "var(--surface-2)" }}>
              <div className="dim" style={{ fontSize: 11.5, fontWeight: 600, textTransform: "uppercase", marginBottom: 8 }}>2. Intent &amp; Consent</div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 10 }}>
                <span className={`badge ${res.is_opt_out ? "badge-danger" : "badge-info"}`}>
                  {res.is_opt_out ? "OPT-OUT (STOP)" : res.interpretation.intent}
                </span>
                <span className="badge badge-no-dot">{res.language_detected}</span>
                <span className="badge badge-no-dot mono">{Math.round(res.interpretation.confidence * 100)}%</span>
              </div>
              <div style={{ fontSize: 12.5, color: "var(--ink-2)", display: "flex", flexDirection: "column", gap: 4 }}>
                <div><strong>Address line:</strong> {res.interpretation.address_line1 || "—"}</div>
                <div><strong>Landmark:</strong> {res.interpretation.landmark || "—"}</div>
                <div><strong>Pincodes found:</strong> {res.pincode_candidates.length ? res.pincode_candidates.join(", ") : "—"}</div>
              </div>
            </div>

            <div className="card card-pad" style={{ background: "var(--surface-2)" }}>
              <div className="dim" style={{ fontSize: 11.5, fontWeight: 600, textTransform: "uppercase", marginBottom: 8 }}>3. Date &amp; Slot (IST)</div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 10 }}>
                <span className={`badge ${res.date.status === "resolved" ? "badge-ok" : res.date.status === "rejected" ? "badge-danger" : "badge-warn"}`}>
                  date: {res.date.status}
                </span>
                <span className={`badge ${res.slot.status === "resolved" ? "badge-ok" : res.slot.status === "rejected" ? "badge-danger" : ""}`}>
                  slot: {res.slot.status}
                </span>
              </div>
              <div style={{ fontSize: 12.5, color: "var(--ink-2)", display: "flex", flexDirection: "column", gap: 4 }}>
                <div><strong>Resolved day:</strong> <span className="mono">{res.date.day || "—"}</span></div>
                <div><strong>Resolved slot:</strong> <span className="mono">{res.slot.slot || "—"}</span></div>
                <div><strong>Reason / cue:</strong> <span className="mono">{res.date.reason || res.slot.reason || "ok"}</span></div>
                <div><strong>Today (IST):</strong> <span className="mono">{res.today_ist}</span></div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Real Reply Templates Explorer */}
      <div className="card card-pad">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap", marginBottom: 14 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span className="feature-icon info" style={{ marginBottom: 0, width: 30, height: 30 }}><IconGlobe size={15} /></span>
            <div>
              <h3 style={{ fontSize: 16 }}>Fixed Reply Templates ({tpls ? tpls.count : "…"} keys)</h3>
              <p className="dim" style={{ margin: 0, fontSize: 12.5 }}>
                Served straight from <code>app/replies.py</code>. No LLM generates customer text, guaranteeing zero discount/refund promises.
              </p>
            </div>
          </div>
          <div className="story-toggle">
            {["en", "hinglish", "hi", "ta"].map((l) => (
              <button key={l} className={lang === l ? "active" : ""} onClick={() => setLang(l)}>
                {l === "en" ? "English" : l === "hinglish" ? "Hinglish" : l === "hi" ? "हिंदी" : "தமிழ்"}
              </button>
            ))}
          </div>
        </div>
        {!tpls ? (
          <div className="skel" style={{ height: 180 }} />
        ) : (
          <div className="table-wrap" style={{ maxHeight: 380, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 10 }}>
            <table>
              <thead>
                <tr>
                  <th style={{ width: 220 }}>Template Key</th>
                  <th>Customer-Facing Copy ({lang})</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(tpls.templates).map(([key, map]) => (
                  <tr key={key}>
                    <td className="mono" style={{ fontSize: 12, fontWeight: 600 }}>{key}</td>
                    <td style={{ color: "var(--ink-2)" }}>{map[lang]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div style={{ marginTop: 14, display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }} className="dim">
        <IconShield size={14} /> Note: Hindi and Tamil templates are drafted by AI and flagged for native speaker review before production rollout.
      </div>
    </div>
  );
}
