import React, { useMemo, useState } from "react";

// Mirrors app/pii.py regex logic strictly in the browser for interactive inspection
function maskPreview(text) {
  let out = text;
  const tokens = [];
  let pc = 0, ec = 0, nc = 0;

  out = out.replace(/(?<!\d)(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)/g, (m) => {
    pc += 1;
    const tok = `[PHONE_${pc}]`;
    tokens.push({ tok, kind: "phone", len: m.length });
    return tok;
  });
  out = out.replace(/[\w.+-]+@[\w-]+\.[\w.-]+/g, (m) => {
    ec += 1;
    const tok = `[EMAIL_${ec}]`;
    tokens.push({ tok, kind: "email", len: m.length });
    return tok;
  });
  out = out.replace(/(?<!\d)\d{5,7}(?!\d)/g, (m) => {
    nc += 1;
    const tok = `[PIN_${nc}]`;
    tokens.push({ tok, kind: "pincode/digits", len: m.length });
    return tok;
  });
  return { masked: out, tokens };
}

export default function SafetyPage() {
  const [sample, setSample] = useState(
    "Call me on +91 98765 43210 or email rahul@example.com, my new pincode is 560038"
  );
  const res = useMemo(() => maskPreview(sample), [sample]);

  return (
    <div className="wrap-wide">
      <div className="band-head">
        <div>
          <span className="hero-kicker" style={{ marginBottom: 8 }}>Safety &amp; Legal Compliance · M6</span>
          <h2>Privacy, Consent, and Zero False Promises</h2>
          <p>
            Every legal requirement from Dellivery&apos;s brief is enforced deterministically in Python and PostgreSQL—never left to prompt instructions alone.
          </p>
        </div>
      </div>

      {/* Live PII Playground */}
      <div className="panel panel-pad" style={{ marginBottom: 20 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12, flexWrap: "wrap", gap: 8 }}>
          <div>
            <h3 style={{ fontSize: 16 }}>Interactive PII Masker Preview</h3>
            <p className="dim" style={{ margin: "2px 0 0", fontSize: 12.5 }}>
              Type a phone number, email, or 5–7 digit pincode to see what <code>app/pii.py</code> sends to an LLM prompt.
            </p>
          </div>
          <span className="badge badge-ok">{res.tokens.length} redacted</span>
        </div>
        <div className="eval-grid" style={{ marginBottom: 0 }}>
          <label className="field">
            Raw customer message
            <textarea
              className="input"
              style={{ height: 96, padding: 12, resize: "vertical", fontFamily: "inherit" }}
              value={sample}
              onChange={(e) => setSample(e.target.value)}
            />
          </label>
          <div className="field">
            Sanitised text leaving our process
            <div className="code-box" style={{ minHeight: 96, display: "flex", alignItems: "flex-start" }}>
              {res.masked || "—"}
            </div>
          </div>
        </div>
        <p className="dim" style={{ fontSize: 12, margin: "12px 0 0" }}>
          Honest limitation: a customer-typed <em>new</em> street line (&ldquo;Flat 302, Shanti Apartments&rdquo;) is free text that an LLM must read to extract character spans, so it still reaches the model provider. Known phones, emails, names, pincodes, and the shipment&apos;s existing address are stripped before any call.
        </p>
      </div>

      <div className="bento">
        <div className="panel bento-box">
          <span className="bento-kicker">Rule 1 · app/outbound.py</span>
          <h3>STOP Opt-Out Release Door</h3>
          <p>
            <code>policy.is_opt_out()</code> runs before any model call. <code>outbound.stop()</code> locks the case row, cancels queued sends, withholds unreleased messages, and emits one localized acknowledgement once.
          </p>
        </div>
        <div className="panel bento-box">
          <span className="bento-kicker">Rule 2 · app/replies.py</span>
          <h3>No Refunds or Discounts</h3>
          <p>
            The agent never generates free-form replies. Every outbound sentence comes from fixed templates in EN, Hinglish, Hindi, and Tamil—and an automated test fails if any template promises money or free delivery.
          </p>
        </div>
        <div className="panel bento-box">
          <span className="bento-kicker">Rule 3 · app/crypto.py</span>
          <h3>Tenant Key Encryption</h3>
          <p>
            TMS API keys are encrypted at rest with AES-256-GCM, a fresh 96-bit nonce, and <code>tenant:&#123;id&#125;</code> associated data. Tenant lookup uses HMAC-SHA256 so leaked DB dumps cannot be brute-forced.
          </p>
        </div>
      </div>
    </div>
  );
}
