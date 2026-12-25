import React, { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api.js";
import { IconAlert, IconCheck, IconRefresh, IconZap } from "./Icons.jsx";

const ALL_ACTIONS = ["reattempt", "address_update", "prepaid", "rto"];
const ALL_LANGS = ["en", "hinglish", "hi", "ta"];
const TONES = ["friendly", "formal", "concise"];

export default function BrandsPage({ me, onGoLogin, onNotify }) {
  const [brands, setBrands] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [brand, setBrand] = useState("");
  const [tone, setTone] = useState("friendly");
  const [actions, setActions] = useState(ALL_ACTIONS);
  const [langs, setLangs] = useState(ALL_LANGS);
  const [busy, setBusy] = useState(false);
  const [polling, setPolling] = useState(false);
  const [pollResult, setPollResult] = useState(null);

  const load = useCallback(() => {
    if (!me) { setLoading(false); return; }
    setLoading(true);
    api("/brands")
      .then((d) => { setBrands(d.brands || []); setError(""); })
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) onGoLogin?.();
        else setError(e.message);
      })
      .finally(() => setLoading(false));
  }, [me, onGoLogin]);

  useEffect(() => { load(); }, [load]);

  if (!me) {
    return (
      <div className="workspace-content" style={{ maxWidth: 560, paddingTop: 64 }}>
        <div className="card card-pad" style={{ textAlign: "center", padding: "36px 28px" }}>
          <h1 style={{ fontSize: 22, marginBottom: 8 }}>Sign in to manage Brand Configs</h1>
          <p className="dim" style={{ margin: "0 0 20px" }}>
            G2 per-brand policy rules (tone, allowed actions, languages) and paginated TMS polling are tenant-scoped to signed-in operators.
          </p>
          <button className="btn btn-brand" onClick={onGoLogin}>Operator Sign In</button>
        </div>
      </div>
    );
  }

  const toggleItem = (list, setList, val) => {
    setList(list.includes(val) ? list.filter((x) => x !== val) : [...list, val]);
  };

  const saveBrand = async (e) => {
    e.preventDefault();
    if (!brand.trim()) return;
    setBusy(true);
    setError("");
    try {
      await api("/brands", {
        method: "PUT",
        body: { brand: brand.trim(), tone, allowed_actions: actions, languages: langs },
      });
      onNotify?.(`Saved policy for ${brand.trim()}`, "ok");
      setBrand("");
      await load();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const removeBrand = async (name) => {
    try {
      await api(`/brands/${encodeURIComponent(name)}`, { method: "DELETE" });
      onNotify?.(`Removed ${name} override`, "ok");
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const runPoll = async () => {
    setPolling(true);
    setPollResult(null);
    setError("");
    try {
      const r = await api("/poll?max_pages=1&per_page=25", { method: "POST" });
      setPollResult(r);
      onNotify?.(`Polled ${r.seen} NDRs (${r.ingested} new)`, "ok");
    } catch (err) {
      setError(err.message);
    } finally {
      setPolling(false);
    }
  };

  return (
    <div className="workspace-content">
      <div className="page-head">
        <div>
          <h1>Brand Configs &amp; NDR Polling</h1>
          <p>G2 per-brand rules enforced live in <code>Service._snapshot()</code> and <code>_language()</code>, plus manual paginated TMS polling.</p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn btn-brand btn-sm" onClick={runPoll} disabled={polling}>
            <IconZap size={13} /> {polling ? "Polling TMS…" : "Poll Open NDRs"}
          </button>
          <button className="btn btn-sm" onClick={load}><IconRefresh size={13} /> Refresh</button>
        </div>
      </div>

      {pollResult && (
        <div className="card card-pad" style={{ marginBottom: 16, background: "var(--ok-soft)", borderColor: "var(--ok-border)", display: "flex", gap: 16, alignItems: "center", flexWrap: "wrap" }}>
          <span className="badge badge-ok"><IconCheck size={12} /> Poll complete</span>
          <span className="mono" style={{ fontSize: 12.5 }}>
            pages={pollResult.pages} · seen={pollResult.seen} · ingested={pollResult.ingested} · has_more={String(pollResult.has_more)}
          </span>
        </div>
      )}

      {error && <div className="alert-err" style={{ marginBottom: 14 }}><IconAlert size={15} /> {error}</div>}

      <div className="grid-2" style={{ gridTemplateColumns: "0.9fr 1.1fr" }}>
        <div className="card card-pad">
          <h3 style={{ fontSize: 16, marginBottom: 12 }}>Add or Update Brand Rule</h3>
          <form onSubmit={saveBrand} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <label className="field">
              Brand name (e.g. Wakefit, boAt, Plum)
              <input className="input" value={brand} onChange={(e) => setBrand(e.target.value)} placeholder="Wakefit" required />
            </label>
            <label className="field">
              Tone
              <select className="select" value={tone} onChange={(e) => setTone(e.target.value)}>
                {TONES.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </label>
            <div className="field">
              <span>Allowed actions</span>
              <div className="chip-row">
                {ALL_ACTIONS.map((a) => (
                  <button type="button" key={a} className={`chip ${actions.includes(a) ? "active" : ""}`} onClick={() => toggleItem(actions, setActions, a)}>
                    {a}
                  </button>
                ))}
              </div>
            </div>
            <div className="field">
              <span>Supported languages</span>
              <div className="chip-row">
                {ALL_LANGS.map((l) => (
                  <button type="button" key={l} className={`chip ${langs.includes(l) ? "active" : ""}`} onClick={() => toggleItem(langs, setLangs, l)}>
                    {l}
                  </button>
                ))}
              </div>
            </div>
            <button className="btn btn-brand" type="submit" disabled={busy || !brand.trim() || langs.length === 0}>
              {busy ? "Saving…" : "Save Brand Config"}
            </button>
          </form>
        </div>

        <div className="card" style={{ overflow: "hidden" }}>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>brand</th>
                  <th>tone</th>
                  <th>allowed actions</th>
                  <th>languages</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr><td colSpan="5"><div className="skel" /></td></tr>
                ) : brands.length === 0 ? (
                  <tr><td colSpan="5" style={{ textAlign: "center", padding: 34, color: "var(--ink-3)" }}>No custom brand overrides yet. All brands default to friendly, all 4 actions, all 4 languages.</td></tr>
                ) : (
                  brands.map((b) => (
                    <tr key={b.brand}>
                      <td style={{ fontWeight: 600 }}>{b.brand}</td>
                      <td><span className="badge badge-no-dot">{b.tone}</span></td>
                      <td className="mono" style={{ fontSize: 11 }}>{b.allowed_actions.join(", ")}</td>
                      <td className="mono" style={{ fontSize: 11 }}>{b.languages.join(", ")}</td>
                      <td>
                        <button
                          className="btn btn-ghost btn-sm"
                          onClick={() => { setBrand(b.brand); setTone(b.tone); setActions(b.allowed_actions); setLangs(b.languages); }}
                        >
                          Edit
                        </button>
                        <button className="btn btn-danger btn-sm" style={{ marginLeft: 4 }} onClick={() => removeBrand(b.brand)}>
                          Delete
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
