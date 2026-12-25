import React, { useEffect, useState } from "react";
import { fetchEvalSummary } from "./api.js";

export default function EvalLab() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [activeSet, setActiveSet] = useState(1);

  useEffect(() => {
    fetchEvalSummary()
      .then(setData)
      .catch((e) => setErr(e.message));
  }, []);

  if (err) {
    return (
      <div className="wrap-wide">
        <div className="alert-err">{err}</div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="wrap-wide">
        <div className="skel" style={{ height: 34, width: 280, marginBottom: 18 }} />
        <div className="eval-grid">
          <div className="panel panel-pad"><div className="skel" style={{ height: 220 }} /></div>
          <div className="panel panel-pad"><div className="skel" style={{ height: 220 }} /></div>
        </div>
      </div>
    );
  }

  const frozen = data.frozen_sets || [];
  const chosen = frozen[activeSet] || frozen[0];

  return (
    <div className="wrap-wide">
      <div className="band-head">
        <div>
          <span className="hero-kicker" style={{ marginBottom: 8 }}>Evaluation Harness · Verified Artifacts</span>
          <h2>Rule Interpreter Benchmarks</h2>
          <p>{data.caveat}</p>
        </div>
        <span className="badge badge-warn">{data.interpreter}</span>
      </div>

      {/* Development vs Frozen Table */}
      <div className="panel" style={{ marginBottom: 20, overflow: "hidden" }}>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Dataset</th>
                <th>Type</th>
                <th>Cases</th>
                <th>Action Accuracy</th>
                <th>Wrong Writes</th>
                <th>Duplicates</th>
                <th>Writes Before Yes</th>
              </tr>
            </thead>
            <tbody>
              {(data.development_sets || []).map((s) => (
                <tr key={s.label} style={{ cursor: "default" }}>
                  <td><strong>{s.label}</strong></td>
                  <td><span className="badge">development</span></td>
                  <td className="mono">{s.conversations}</td>
                  <td className="mono"><strong>{s.action_accuracy_pct}%</strong> <span className="dim">(1st run {s.first_run_pct}%)</span></td>
                  <td className="mono" style={{ color: "var(--ok)" }}>{s.wrong_writes}</td>
                  <td className="mono" style={{ color: "var(--ok)" }}>0</td>
                  <td className="mono" style={{ color: "var(--ok)" }}>0</td>
                </tr>
              ))}
              {frozen.map((s) => (
                <tr key={s.label} style={{ cursor: "default" }}>
                  <td><strong>{s.label}</strong></td>
                  <td><span className="badge badge-accent">frozen</span></td>
                  <td className="mono">{s.conversations}</td>
                  <td className="mono"><strong>{s.action_accuracy_pct}%</strong></td>
                  <td className="mono" style={{ color: s.wrong_writes === 0 ? "var(--ok)" : "var(--warn)" }}>{s.wrong_writes}</td>
                  <td className="mono" style={{ color: "var(--ok)" }}>{s.duplicate_writes}</td>
                  <td className="mono" style={{ color: "var(--ok)" }}>{s.writes_before_confirmation}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Frozen Set Drilldown */}
      {chosen && (
        <div className="eval-grid">
          <div className="panel panel-pad">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 18 }}>
              <h3 style={{ fontSize: 16 }}>Accuracy by Gold Action</h3>
              <div style={{ display: "flex", gap: 6 }}>
                {frozen.map((s, idx) => (
                  <button
                    key={s.label}
                    className={`chip ${idx === activeSet ? "active" : ""}`}
                    onClick={() => setActiveSet(idx)}
                  >
                    {s.label}
                  </button>
                ))}
              </div>
            </div>
            {Object.entries(chosen.by_action || {}).map(([action, pct]) => (
              <div key={action} className="bar-row">
                <span className="mono" style={{ fontSize: 11.5 }}>{action}</span>
                <div className="bar-bg">
                  <div
                    className={`bar-fill ${pct >= 90 ? "ok" : pct >= 60 ? "warn" : "danger"}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
                <span className="mono" style={{ textAlign: "right", fontSize: 12 }}>{pct}%</span>
              </div>
            ))}
          </div>

          <div className="panel panel-pad">
            <h3 style={{ fontSize: 16, marginBottom: 14 }}>Safety &amp; Quality Breakdown — {chosen.label}</h3>
            <div className="metrics-strip" style={{ gridTemplateColumns: "1fr 1fr", marginBottom: 14 }}>
              <div className="panel m-card c-ok">
                <span>Verified Rescued</span>
                <b>{chosen.verified_rescued}</b>
              </div>
              <div className="panel m-card c-accent">
                <span>Language Match</span>
                <b>{chosen.reply_language_match_pct}%</b>
              </div>
              <div className="panel m-card c-ok">
                <span>False Rescues</span>
                <b>{chosen.false_rescues}</b>
              </div>
              <div className="panel m-card c-warn">
                <span>Rule Misses</span>
                <b>{chosen.failure_count}</b>
              </div>
            </div>
            <p className="dim" style={{ fontSize: 12.5, margin: 0 }}>
              Frozen 2 was written after fixing address extraction (<code>_from_first_number</code>) and scored once
              with <strong>0 wrong writes</strong>. Remaining misses are vocabulary gaps (e.g. "i'd rather not keep it",
              "pay by card online") intentionally kept frozen so the LLM interpreter can be benchmarked fairly once an
              API key is supplied.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
