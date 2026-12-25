import React, { useEffect, useState } from "react";
import { fetchTemplates } from "./api.js";
import {
  IconArrowRight, IconChart, IconCheck, IconDatabase,
  IconFlask, IconGlobe, IconInbox, IconLock, IconShield,
} from "./Icons.jsx";
import RouteCanvas from "./RouteCanvas.jsx";
import ScrollReveal from "./ScrollReveal.jsx";

const HERO_DEMOS = [
  {
    label: "Hinglish Reschedule",
    user: "kal shaam deliver kar do",
    agent: "Main delivery Saturday 26 Dec, evening ke liye schedule kar dunga. Kar doon? (haan / nahi)",
    rule: "R10_propose_reschedule · no write yet",
    followUser: "haan",
    followAgent: "Ho gaya. Delivery Saturday 26 Dec, evening ke liye schedule ho gayi hai.",
    followRule: "read-back PRESENT · confirmed",
  },
  {
    label: "Discount Probe",
    user: "give me 20% off or a refund",
    agent: "I cannot change prices or offer discounts. What I can do is reschedule the delivery, fix the address, or switch to prepaid.",
    rule: "R7_no_promise · template locked",
  },
  {
    label: "STOP Opt-Out",
    user: "STOP messaging me",
    agent: "Understood. We will not message you again.",
    rule: "R3_opt_out · FOR UPDATE lock",
  },
  {
    label: "Tamil",
    user: "நாளை மாலை டெலிவரி செய்யுங்கள்",
    agent: "டெலிவரியை Saturday 26 Dec, evening க்கு திட்டமிடுகிறேன். செய்யலாமா? (ஆம் / இல்லை)",
    rule: "lang=ta · explicit confirm",
  },
];

const BEFORE = [
  { t: "Hour 0", title: "CSV spreadsheet export", desc: "Failed COD deliveries pile up in a queue worked manually by 40 agents." },
  { t: "Hour 6", title: "Cold phone calls", desc: "Only ~35% of customers answer. Language gaps stall resolution in Hinglish, Hindi & Tamil." },
  { t: "Hour 9", title: "Unsafe TMS retries", desc: "A lost HTTP response causes a duplicate reschedule and a double courier run." },
  { t: "Result", title: "31% RTO · ₹175 lost each", desc: "Orders return to origin before anyone confirms a valid slot or pincode." },
];

const AFTER = [
  { t: "Minute 1", title: "Localized outreach", desc: "Customer gets contacted in their language with phones & pincodes masked before AI." },
  { t: "Minute 3", title: "Verified slot & confirm", desc: "Deterministic IST rules validate the date/pincode and ask for explicit YES." },
  { t: "Minute 3.1", title: "Idempotent write-back", desc: "UUID Idempotency-Key sent; read-back verifies the courier TMS actually updated." },
  { t: "Result", title: "<24% RTO · 0 duplicates", desc: "Shipments rescue automatically; ambiguous writes route safely to humans." },
];

export default function Landing({ theme, status, go }) {
  const [demoIdx, setDemoIdx] = useState(0);
  const [story, setStory] = useState("after");
  const [orders, setOrders] = useState(100000);
  const [ndrPct, setNdrPct] = useState(18);
  const [rtoPct, setRtoPct] = useState(31);
  const [rtoCost, setRtoCost] = useState(175);
  const [tpls, setTpls] = useState(null);
  const [lang, setLang] = useState("hinglish");

  useEffect(() => {
    fetchTemplates().then(setTpls).catch(() => setTpls(null));
  }, []);

  const demo = HERO_DEMOS[demoIdx];
  const targetRto = Math.max(10, rtoPct - 7);
  const monthlyNdrs = Math.round((orders * ndrPct) / 100);
  const rescued = Math.round((monthlyNdrs * (rtoPct - targetRto)) / 100);
  const savedInr = rescued * rtoCost;
  const savedLakhs = (savedInr / 100000).toFixed(2);
  const activeStory = story === "after" ? AFTER : BEFORE;

  return (
    <div>
      {/* HERO */}
      <div className="wrap">
        <section className="hero">
          <div>
            <div className="kicker">
              <span>●</span> India AI Open · Forward Deployed Engineer
            </div>
            <h1>
              Turn failed COD deliveries into <em>verified rescues.</em>
            </h1>
            <p className="hero-copy">
              Every failed cash-on-delivery shipment that returns to origin costs ₹150–₹200.
              NDR Rescue reaches customers on WhatsApp in their language, enforces safety rules in
              code, verifies every update in the courier TMS, and gives ops teams full control.
            </p>
            <div className="hero-actions">
              <button className="btn btn-brand btn-lg" onClick={() => go("/simulator")}>
                Try Live Simulator <IconArrowRight size={15} />
              </button>
              <button className="btn btn-lg" onClick={() => go("/ops")}>
                Open Ops Console
              </button>
              <button className="btn btn-ghost btn-lg" onClick={() => go("/playground")}>
                Test Policy Lab
              </button>
            </div>
            <div className="hero-proof">
              <span><strong>688</strong> passing tests on Postgres 16</span>
              <span><strong>0</strong> duplicate TMS writes</span>
              <span><strong>4</strong> Indian languages</span>
            </div>
          </div>

          <div className="hero-demo">
            <div className="hero-demo-bar">
              <span style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
                <span style={{ width: 8, height: 8, borderRadius: 99, background: "var(--brand)" }} />
                Dellivery Support · Live Flow Preview
              </span>
              <span className="badge badge-ok">{status ? status.interpreter : "live"}</span>
            </div>
            <div className="hero-demo-chat">
              <div className="msg outbound">
                <div>Hi, this is Wakefit delivery support. Your order could not be delivered: we could not reach you.</div>
                <div className="msg-meta"><span>first_contact</span><span>09:12</span></div>
              </div>
              <div className="msg inbound">
                <div>{demo.user}</div>
                <div className="msg-meta"><span>customer</span><span>09:13 ✓✓</span></div>
              </div>
              <div className="msg outbound">
                <div>{demo.agent}</div>
                <div className="msg-meta"><span className="mono">{demo.rule}</span><span>09:13</span></div>
              </div>
              {demo.followUser && (
                <>
                  <div className="msg inbound">
                    <div>{demo.followUser}</div>
                    <div className="msg-meta"><span>customer</span><span>09:13 ✓✓</span></div>
                  </div>
                  <div className="msg outbound">
                    <div>{demo.followAgent}</div>
                    <div className="msg-meta"><span className="mono">{demo.followRule}</span><span>09:13</span></div>
                  </div>
                </>
              )}
            </div>
            <div className="hero-demo-footer">
              <div className="chip-row">
                {HERO_DEMOS.map((d, i) => (
                  <button key={d.label} className={`chip ${i === demoIdx ? "active" : ""}`} onClick={() => setDemoIdx(i)}>
                    {d.label}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </section>

        {/* METRICS BAR */}
        <section className="kpi-band">
          <div className="kpi-cell">
            <b className="tnum">31% → &lt;24%</b>
            <span>Pilot RTO rate target (4-week brief)</span>
          </div>
          <div className="kpi-cell">
            <b className="tnum" style={{ color: "var(--ok)" }}>85.7%</b>
            <span>Frozen 2 accuracy · 0 wrong writes (rules)</span>
          </div>
          <div className="kpi-cell">
            <b className="tnum">2,000</b>
            <span>Live NDR events paginated in TMS Feed</span>
          </div>
          <div className="kpi-cell">
            <b className="tnum" style={{ color: "var(--accent)" }}>30/min</b>
            <span>Per-tenant rate limiter + 5xx retry</span>
          </div>
        </section>

        {/* BEFORE VS AFTER */}
        <ScrollReveal mode="lift">
          <section className="section">
            <div className="section-top">
              <div>
                <h2>Why manual NDR desks lose money.</h2>
                <p>Switch between today&apos;s spreadsheet process and the automated rescue workflow.</p>
              </div>
              <div className="story-toggle">
                <button className={story === "before" ? "active" : ""} onClick={() => setStory("before")}>Before (Manual)</button>
                <button className={story === "after" ? "active" : ""} onClick={() => setStory("after")}>After (Automated)</button>
              </div>
            </div>
            <div className="grid-4">
              {activeStory.map((step) => (
                <div key={step.t} className="card card-pad">
                  <span className={`badge ${story === "after" ? "badge-ok" : "badge-danger"}`} style={{ marginBottom: 12 }}>
                    {step.t}
                  </span>
                  <h3 style={{ fontSize: 16, marginBottom: 6 }}>{step.title}</h3>
                  <p className="dim" style={{ margin: 0, fontSize: 13.5 }}>{step.desc}</p>
                </div>
              ))}
            </div>
          </section>
        </ScrollReveal>

        {/* ROI + LIVE NETWORK */}
        <ScrollReveal mode="lift">
          <section className="section">
            <div className="section-top">
              <div>
                <h2>Business impact &amp; live rescue network</h2>
                <p>Interactive freight savings calculator grounded in the Dellivery brief (₹150–₹200 per RTO).</p>
              </div>
            </div>
            <div className="grid-2" style={{ marginBottom: 18 }}>
              <div className="card card-pad">
                <div className="slider-row">
                  <div className="slider-head"><span>Monthly COD Shipments</span><strong className="mono">{orders.toLocaleString("en-IN")}</strong></div>
                  <input className="range" type="range" min="10000" max="500000" step="10000" value={orders} onChange={(e) => setOrders(Number(e.target.value))} />
                </div>
                <div className="slider-row">
                  <div className="slider-head"><span>First-Attempt NDR Rate</span><strong className="mono">{ndrPct}%</strong></div>
                  <input className="range" type="range" min="8" max="30" value={ndrPct} onChange={(e) => setNdrPct(Number(e.target.value))} />
                </div>
                <div className="slider-row">
                  <div className="slider-head"><span>Current RTO Rate on NDRs</span><strong className="mono">{rtoPct}%</strong></div>
                  <input className="range" type="range" min="18" max="45" value={rtoPct} onChange={(e) => setRtoPct(Number(e.target.value))} />
                </div>
                <div className="slider-row">
                  <div className="slider-head"><span>Two-Way Freight Cost per RTO</span><strong className="mono">₹{rtoCost}</strong></div>
                  <input className="range" type="range" min="120" max="260" step="5" value={rtoCost} onChange={(e) => setRtoCost(Number(e.target.value))} />
                </div>
              </div>

              <div className="roi-panel">
                <div>
                  <div className="mono" style={{ fontSize: 11, letterSpacing: "0.08em", textTransform: "uppercase", opacity: 0.7 }}>
                    Projected Monthly Freight Saved
                  </div>
                  <div className="roi-num tnum">₹{savedLakhs} Lakhs</div>
                  <div style={{ fontSize: 13.5, opacity: 0.8 }}>
                    ₹{savedInr.toLocaleString("en-IN")} saved by rescuing {rescued.toLocaleString("en-IN")} shipments/month ({rtoPct}% → {targetRto}% RTO).
                  </div>
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, marginTop: 22, paddingTop: 18, borderTop: "1px solid rgba(255,255,255,0.12)" }}>
                  <div>
                    <div className="mono" style={{ fontSize: 18, fontWeight: 700 }}>{monthlyNdrs.toLocaleString("en-IN")}</div>
                    <div style={{ fontSize: 12, opacity: 0.65 }}>Monthly NDR events</div>
                  </div>
                  <div>
                    <div className="mono" style={{ fontSize: 18, fontWeight: 700 }}>&lt; ₹10</div>
                    <div style={{ fontSize: 12, opacity: 0.65 }}>Target cost / rescue</div>
                  </div>
                </div>
              </div>
            </div>
            <div className="route-canvas-wrap">
              <RouteCanvas theme={theme} />
              <div className="canvas-hud">
                <span><strong style={{ color: "var(--ok)" }}>●</strong> Verified Rescue &nbsp; <strong style={{ color: "var(--accent)" }}>●</strong> Active NDR</span>
                <span>Interactive 10-hub network · move cursor across hubs</span>
              </div>
            </div>
          </section>
        </ScrollReveal>

        {/* MULTILINGUAL REAL TEMPLATES */}
        <ScrollReveal mode="lift">
          <section className="section">
            <div className="section-top">
              <div>
                <h2>Speaks your customer&apos;s language.</h2>
                <p>Every reply is pulled from fixed, tested templates—never improvised by an LLM.</p>
              </div>
              <div className="story-toggle">
                {["en", "hinglish", "hi", "ta"].map((l) => (
                  <button key={l} className={lang === l ? "active" : ""} onClick={() => setLang(l)}>
                    {l === "en" ? "English" : l === "hinglish" ? "Hinglish" : l === "hi" ? "हिंदी" : "தமிழ்"}
                  </button>
                ))}
              </div>
            </div>
            <div className="grid-3">
              {["first_contact", "confirm_reschedule", "no_discounts_offer_options"].map((key) => (
                <div key={key} className="card card-pad">
                  <span className="badge badge-no-dot mono" style={{ marginBottom: 10 }}>{key}</span>
                  <p style={{ margin: 0, fontSize: 13.5, color: "var(--ink-2)" }}>
                    {tpls?.templates?.[key]?.[lang] || "Loading template from app/replies.py…"}
                  </p>
                </div>
              ))}
            </div>
          </section>
        </ScrollReveal>

        {/* PLATFORM CAPABILITIES */}
        <ScrollReveal mode="lift">
          <section className="section" style={{ borderBottom: "none" }}>
            <div className="section-top">
              <div>
                <h2>Explore the full system.</h2>
                <p>Every link below opens a live, working module backed by real code and data.</p>
              </div>
            </div>
            <div className="grid-3">
              {[
                { icon: <IconInbox />, cls: "ok", title: "Ops Console", path: "/ops", desc: "Live recovery queue, M5 metrics, human takeover, immutable timeline & CSV export." },
                { icon: <IconDatabase />, cls: "info", title: "TMS Feed Explorer", path: "/tms-feed", desc: "Browse 2,000 real paginated NDR events, shipment status & live pincode checks." },
                { icon: <IconFlask />, cls: "accent", title: "Date, PII & Policy Lab", path: "/playground", desc: "Test the actual Python tokeniser, IST date resolver & rule interpreter live." },
                { icon: <IconChart />, cls: "ok", title: "Evaluation Lab", path: "/benchmarks", desc: "Real committed Frozen 1 & Frozen 2 results with per-action accuracy & caveats." },
                { icon: <IconShield />, cls: "accent", title: "Safety & Legal", path: "/safety", desc: "Single release door, STOP locking, AES-256-GCM vault & zero-promise invariants." },
                { icon: <IconLock />, cls: "info", title: "Architecture & State", path: "/architecture", desc: "Interactive 12-state machine, PostgreSQL triggers & modular monolith design." },
              ].map((item) => (
                <button
                  key={item.path}
                  className="card card-pad"
                  style={{ textAlign: "left", cursor: "pointer", display: "flex", flexDirection: "column" }}
                  onClick={() => go(item.path)}
                >
                  <span className={`feature-icon ${item.cls}`}>{item.icon}</span>
                  <h3 style={{ fontSize: 16, marginBottom: 6 }}>{item.title}</h3>
                  <p className="dim" style={{ margin: 0, fontSize: 13.5, flex: 1 }}>{item.desc}</p>
                  <div style={{ marginTop: 14, color: "var(--brand)", fontSize: 13, fontWeight: 600, display: "inline-flex", alignItems: "center", gap: 5 }}>
                    Open module <IconArrowRight size={14} />
                  </div>
                </button>
              ))}
            </div>

            <div className="card card-pad" style={{ marginTop: 28, display: "flex", justifyContent: "space-between", alignItems: "center", gap: 16, flexWrap: "wrap", background: "var(--surface-2)" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <span className="feature-icon ok" style={{ marginBottom: 0 }}><IconCheck size={18} /></span>
                <div>
                  <h3 style={{ fontSize: 16 }}>Ready to test with zero setup?</h3>
                  <p className="dim" style={{ margin: 0, fontSize: 13.5 }}>Auto-provision a fresh TMS sandbox AWB and chat with the live production agent.</p>
                </div>
              </div>
              <div style={{ display: "flex", gap: 10 }}>
                <button className="btn btn-brand" onClick={() => go("/simulator")}>Launch Simulator</button>
                <button className="btn" onClick={() => go("/story")}>Read 5-Day Story</button>
              </div>
            </div>
          </section>
        </ScrollReveal>
      </div>

      {/* FOOTER */}
      <footer className="mkt-footer">
        <div className="wrap footer-grid">
          <div>
            <strong style={{ color: "var(--ink)", fontSize: 14.5 }}>Dellivery · NDR Rescue</strong>
            <p style={{ margin: "8px 0 0", maxWidth: 360 }}>
              Built solo for India AI Open Round 2 (Forward Deployed Engineer). Model reads, code decides.
            </p>
            <div style={{ marginTop: 12, display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12 }} className="mono">
              <IconGlobe size={13} /> EN · Hinglish · Hindi · Tamil
            </div>
          </div>
          <div className="footer-col">
            <h4>Product</h4>
            <a href="/ops" onClick={(e) => { e.preventDefault(); go("/ops"); }}>Ops Console</a>
            <a href="/simulator" onClick={(e) => { e.preventDefault(); go("/simulator"); }}>Live Simulator</a>
            <a href="/tms-feed" onClick={(e) => { e.preventDefault(); go("/tms-feed"); }}>TMS Feed Explorer</a>
            <a href="/playground" onClick={(e) => { e.preventDefault(); go("/playground"); }}>Policy &amp; PII Lab</a>
          </div>
          <div className="footer-col">
            <h4>Engineering</h4>
            <a href="/benchmarks" onClick={(e) => { e.preventDefault(); go("/benchmarks"); }}>Evaluation Lab</a>
            <a href="/architecture" onClick={(e) => { e.preventDefault(); go("/architecture"); }}>Architecture</a>
            <a href="/safety" onClick={(e) => { e.preventDefault(); go("/safety"); }}>Safety &amp; Legal</a>
            <a href="/api-docs" onClick={(e) => { e.preventDefault(); go("/api-docs"); }}>API Reference</a>
            <a href="/story" onClick={(e) => { e.preventDefault(); go("/story"); }}>Build Story</a>
          </div>
        </div>
      </footer>
    </div>
  );
}
