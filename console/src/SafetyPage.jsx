import React from "react";
import { IconCheck, IconLock, IconShield } from "./Icons.jsx";

export default function SafetyPage({ go }) {
  return (
    <div className="workspace-content">
      <div className="page-head">
        <div>
          <h1>Safety, Legal &amp; Compliance</h1>
          <p>Every legal rule from Dellivery&apos;s client brief is enforced in Python and PostgreSQL—never delegated to prompt engineering alone.</p>
        </div>
        <button className="btn btn-brand btn-sm" onClick={() => go?.("/playground")}>Test PII Masker Live</button>
      </div>

      <div className="grid-3" style={{ marginBottom: 18 }}>
        <div className="card card-pad">
          <span className="feature-icon ok"><IconShield size={18} /></span>
          <h3 style={{ fontSize: 16, marginBottom: 6 }}>STOP Opt-Out Release Door</h3>
          <p className="dim" style={{ margin: 0, fontSize: 13.5 }}>
            <code>policy.is_opt_out()</code> runs before any model call. <code>outbound.stop()</code> locks the case row, cancels queued sends, withholds unreleased replies, and emits one localized acknowledgement once.
          </p>
        </div>
        <div className="card card-pad">
          <span className="feature-icon accent"><IconCheck size={18} /></span>
          <h3 style={{ fontSize: 16, marginBottom: 6 }}>Zero Refund / Discount Promises</h3>
          <p className="dim" style={{ margin: 0, fontSize: 13.5 }}>
            The agent never generates free-form text. Every outbound reply comes from fixed templates in <code>app/replies.py</code>, and a unit test fails if any template promises refunds, discounts, or free delivery.
          </p>
        </div>
        <div className="card card-pad">
          <span className="feature-icon info"><IconLock size={18} /></span>
          <h3 style={{ fontSize: 16, marginBottom: 6 }}>AES-256-GCM Vault</h3>
          <p className="dim" style={{ margin: 0, fontSize: 13.5 }}>
            TMS API keys are encrypted at rest with fresh 96-bit nonces and <code>tenant:&#123;id&#125;</code> associated data. Tenant lookup uses HMAC-SHA256 so leaked DB dumps cannot be brute-forced.
          </p>
        </div>
      </div>

      <div className="card card-pad">
        <h3 style={{ fontSize: 16, marginBottom: 10 }}>PII Redaction Boundary &amp; Honest Limitation</h3>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Data Type</th>
                <th>Handled Before LLM?</th>
                <th>Mechanism</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>Customer phone number</td>
                <td><span className="badge badge-ok">Masked</span></td>
                <td className="dim">Regex + known-phone digit matcher → <code>[PHONE_n]</code></td>
              </tr>
              <tr>
                <td>Email address</td>
                <td><span className="badge badge-ok">Masked</span></td>
                <td className="dim">Pattern tokeniser → <code>[EMAIL_n]</code></td>
              </tr>
              <tr>
                <td>Customer name &amp; existing address</td>
                <td><span className="badge badge-ok">Masked</span></td>
                <td className="dim">Exact &amp; flexible phrase matching from <code>case_contact</code></td>
              </tr>
              <tr>
                <td>Pincodes (any 5–7 digit run)</td>
                <td><span className="badge badge-ok">Masked</span></td>
                <td className="dim">Tokenised to <code>[PIN_n]</code>; checked directly by Python + TMS</td>
              </tr>
              <tr>
                <td>Customer-typed <em>new</em> street line</td>
                <td><span className="badge badge-warn">Residual exposure</span></td>
                <td className="dim">Required as free text when an LLM extracts address spans (documented in <code>ARCHITECTURE.md</code>)</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
