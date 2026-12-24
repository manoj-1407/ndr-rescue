import React, { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api.js";

const STATES = ["detected", "contacted", "reminded", "collecting", "confirming", "write_pending", "uncertain",
  "escalated", "resolved", "rto_confirmed", "closed", "opted_out"];

export default function App() {
  const [me, setMe] = useState(undefined); // undefined = checking, null = signed out
  const [caseId, setCaseId] = useState(null);

  useEffect(() => {
    api("/me").then(setMe).catch(() => setMe(null));
  }, []);

  if (me === undefined) return <p className="pad">loading</p>;
  if (me === null) return <Login onDone={() => api("/me").then(setMe)} />;

  const signOut = async () => {
    await api("/logout", { method: "POST" });
    setMe(null);
    setCaseId(null);
  };
  return (
    <div>
      <header className="bar">
        <strong>NDR console</strong>
        <button onClick={() => setCaseId(null)}>cases</button>
        <span className="grow" />
        <button onClick={signOut}>sign out</button>
      </header>
      <main className="pad">
        {caseId ? <CaseView id={caseId} onBack={() => setCaseId(null)} onAuthLost={() => setMe(null)} />
                : <CaseList onOpen={setCaseId} onAuthLost={() => setMe(null)} />}
      </main>
    </div>
  );
}

function Login({ onDone }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const submit = async (e) => {
    e.preventDefault();
    setError("");
    try {
      await api("/login", { method: "POST", body: { email, password } });
      onDone();
    } catch (err) {
      setError(err.message);
    }
  };
  return (
    <form className="login" onSubmit={submit}>
      <h1>NDR console</h1>
      <label>email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required /></label>
      <label>password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required /></label>
      {error && <p role="alert" className="err">{error}</p>}
      <button type="submit">sign in</button>
    </form>
  );
}

function useGuard(onAuthLost) {
  return useCallback((err) => {
    if (err instanceof ApiError && err.status === 401) onAuthLost();
  }, [onAuthLost]);
}

function CaseList({ onOpen, onAuthLost }) {
  const [state, setState] = useState("");
  const [awb, setAwb] = useState("");
  const [review, setReview] = useState(false);
  const [rows, setRows] = useState([]);
  const [metrics, setMetrics] = useState(null);
  const [error, setError] = useState("");
  const guard = useGuard(onAuthLost);

  useEffect(() => {
    const q = new URLSearchParams();
    if (state) q.set("state", state);
    if (awb) q.set("awb", awb);
    if (review) q.set("needs_review", "true");
    api(`/cases?${q}`).then((d) => { setRows(d.cases); setError(""); }).catch((e) => { guard(e); setError(e.message); });
  }, [state, awb, review, guard]);

  useEffect(() => {
    api("/metrics").then(setMetrics).catch(guard);
  }, [guard]);

  return (
    <section>
      {metrics && <Metrics m={metrics} />}
      <div className="filters">
        <label>state
          <select value={state} onChange={(e) => setState(e.target.value)}>
            <option value="">all</option>
            {STATES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <label>awb<input value={awb} onChange={(e) => setAwb(e.target.value)} placeholder="starts with" /></label>
        <label className="check"><input type="checkbox" checked={review} onChange={(e) => setReview(e.target.checked)} />needs a person</label>
      </div>
      {error && <p role="alert" className="err">{error}</p>}
      <table>
        <thead><tr><th>awb</th><th>state</th><th>reason</th><th>lang</th><th>last write</th><th>updated</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} onClick={() => onOpen(r.id)} className="click">
              <td>{r.awb}{r.opted_out && <span className="tag"> stopped</span>}</td>
              <td>{r.state}</td><td>{r.reason_code}</td><td>{r.language || ""}</td>
              <td>{r.last_intent_status || ""}</td><td>{new Date(r.updated_at).toLocaleString()}</td>
            </tr>
          ))}
          {rows.length === 0 && <tr><td colSpan="6">no cases</td></tr>}
        </tbody>
      </table>
    </section>
  );
}

function Metrics({ m }) {
  const i = m.intents;
  const total = Object.values(m.cases_by_state).reduce((a, b) => a + b, 0);
  const cells = [
    ["cases", total], ["verified rescues", i.rescued], ["return confirmed", i.rto_confirmed],
    ["resolved by a person", i.operator_resolved], ["waiting on the tms", i.unconfirmed],
    ["needs review", i.needs_review], ["write refused", i.failed],
  ];
  return (
    <div className="metrics">
      {cells.map(([k, v]) => <div key={k}><b>{v}</b><span>{k}</span></div>)}
    </div>
  );
}

function CaseView({ id, onBack, onAuthLost }) {
  const [d, setD] = useState(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const guard = useGuard(onAuthLost);
  const load = useCallback(() => api(`/cases/${id}`).then(setD).catch((e) => { guard(e); setError(e.message); }), [id, guard]);
  useEffect(() => { load(); }, [load]);

  const act = async (path, body) => {
    setError("");
    try {
      await api(path, { method: "POST", body });
      await load();
    } catch (e) {
      guard(e);
      setError(e.message);
    }
  };
  if (!d) return <p>{error || "loading"}</p>;
  const c = d.case;
  const review = d.intents.filter((i) => i.status === "needs_review");
  return (
    <section>
      <button onClick={onBack}>back</button>
      <h2>{c.awb} <small>{c.state}{c.opted_out ? " · customer stopped" : ""}</small></h2>
      <p className="dim">{c.brand} · {c.reason_code} · {c.language || "language unknown"}</p>
      {error && <p role="alert" className="err">{error}</p>}
      <div className="actions">
        <button disabled={c.state === "escalated"} onClick={() => act(`/cases/${id}/takeover`)}>take over</button>
        <button onClick={() => act(`/cases/${id}/close`)}>close case</button>
      </div>
      {review.map((i) => (
        <div key={i.id} className="review">
          <b>{i.kind}</b> could not be verified ({i.review_reason || "unknown reason"}). check the courier, then decide:
          <button onClick={() => act(`/intents/${i.id}/resolve`, { outcome: "confirmed" })}>it happened</button>
          <button onClick={() => act(`/intents/${i.id}/resolve`, { outcome: "failed" })}>it did not</button>
        </div>
      ))}
      <div className="cols">
        <div>
          <h3>conversation</h3>
          <ul className="chat">
            {d.messages.map((m) => (
              <li key={m.seq} className={m.direction}>
                <small>{m.author}{m.direction === "outbound" && !m.released ? (m.withheld ? " · withheld" : " · not yet shown") : ""}</small>
                <div>{m.purged ? <em>text removed (retention)</em> : m.text}</div>
              </li>
            ))}
          </ul>
          {c.state === "escalated" && !c.opted_out && (
            <form onSubmit={(e) => { e.preventDefault(); if (text.trim()) { act(`/cases/${id}/message`, { text }); setText(""); } }}>
              <input value={text} onChange={(e) => setText(e.target.value)} placeholder="message to the customer" maxLength={1000} />
              <button type="submit">send</button>
            </form>
          )}
        </div>
        <div>
          <h3>timeline</h3>
          <ul className="timeline">
            {d.timeline.map((e, n) => (
              <li key={n}><small>{new Date(e.at).toLocaleTimeString()}</small> <b>{e.kind}</b> <span className="dim">{e.actor}</span>
                <code>{Object.entries(e.data || {}).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(" ")}</code>
              </li>
            ))}
          </ul>
          <h3>writes</h3>
          <ul>{d.intents.map((i) => <li key={i.id}>{i.kind}: {i.status}{i.confirmed_via ? ` (${i.confirmed_via})` : ""}</li>)}</ul>
        </div>
      </div>
    </section>
  );
}
