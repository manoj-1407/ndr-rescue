import React, { useState } from "react";

const TMS = "https://d2fx6o52qv8n2b.cloudfront.net";

export default function SandboxPage({ onNotify, onOpenSimulator }) {
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [events, setEvents] = useState([]);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(null);
  const [nextPage, setNextPage] = useState(null);
  const [selected, setSelected] = useState(null);
  const [pin, setPin] = useState("400013");
  const [pinResult, setPinResult] = useState(null);
  const [error, setError] = useState("");

  const createKeyAndLoad = async () => {
    setBusy(true);
    setError("");
    try {
      const r = await fetch(`${TMS}/v1/sandbox/tenants`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: "ndr-explorer" }),
      });
      if (!r.ok) throw new Error(`Sandbox returned HTTP ${r.status}`);
      const d = await r.json();
      setApiKey(d.api_key);
      onNotify?.("Created sandbox tenant key with 2,000 real NDR events", "ok");
      await loadPage(d.api_key, 1);
    } catch (e) {
      setError(e.message || "Could not reach TMS sandbox");
    } finally {
      setBusy(false);
    }
  };

  const loadPage = async (keyOverride, p = 1) => {
    const k = (keyOverride ?? apiKey).trim();
    if (!k) return;
    setBusy(true);
    setError("");
    try {
      const r = await fetch(`${TMS}/v1/ndr?status=open&page=${p}&per_page=10`, {
        headers: { Authorization: `Bearer ${k}` },
      });
      if (!r.ok) throw new Error(`GET /v1/ndr failed (HTTP ${r.status})`);
      const d = await r.json();
      setEvents(d.data || []);
      setPage(d.page || p);
      setTotal(d.total ?? null);
      setNextPage(d.next_page ?? null);
    } catch (e) {
      setError(e.message || "Failed to load NDR feed");
    } finally {
      setBusy(false);
    }
  };

  const inspectShipment = async (awb) => {
    if (!apiKey.trim()) return;
    setSelected({ loading: true, awb });
    try {
      const r = await fetch(`${TMS}/v1/shipments/${encodeURIComponent(awb)}`, {
        headers: { Authorization: `Bearer ${apiKey.trim()}` },
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json();
      setSelected({ loading: false, awb, data: d });
    } catch (e) {
      setSelected({ loading: false, awb, error: e.message });
    }
  };

  const checkPin = async (e) => {
    e.preventDefault();
    if (!apiKey.trim() || !pin.trim()) return;
    setPinResult({ loading: true });
    try {
      const r = await fetch(`${TMS}/v1/pincodes/${encodeURIComponent(pin.trim())}`, {
        headers: { Authorization: `Bearer ${apiKey.trim()}` },
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json();
      setPinResult({ loading: false, data: d });
    } catch (e) {
      setPinResult({ loading: false, error: e.message });
    }
  };

  return (
    <div className="wrap-wide">
      <div className="band-head">
        <div>
          <span className="hero-kicker" style={{ marginBottom: 8 }}>Live TMS Feed · Real Paginated Data</span>
          <h2>Sandbox Explorer</h2>
          <p>
            Browse real paginated <code>GET /v1/ndr</code> records (2,000 events per tenant), inspect shipment timelines, and test live pincode serviceability straight against Dellivery&apos;s CloudFront TMS sandbox.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button className="btn btn-accent" onClick={createKeyAndLoad} disabled={busy}>
            {busy ? "Loading…" : "Auto-Generate Key & Load Feed"}
          </button>
          <button className="btn" onClick={onOpenSimulator}>Open Simulator →</button>
        </div>
      </div>

      {/* Controls */}
      <div className="glass-panel filter-bar" style={{ marginBottom: 16 }}>
        <input
          className="input mono"
          type="password"
          style={{ flex: 1, minWidth: 220 }}
          value={apiKey}
          onChange={(e) => setApiKey(e.target.value)}
          placeholder="Paste sandbox Bearer key or click Auto-Generate"
        />
        <button className="btn btn-ink btn-sm" onClick={() => loadPage(apiKey, 1)} disabled={busy || !apiKey.trim()}>
          Load Page 1
        </button>
        <form onSubmit={checkPin} style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <input
            className="input mono"
            style={{ width: 110 }}
            value={pin}
            onChange={(e) => setPin(e.target.value)}
            placeholder="Pincode"
          />
          <button className="btn btn-sm" type="submit" disabled={!apiKey.trim()}>Check Pin</button>
        </form>
        {pinResult && !pinResult.loading && pinResult.data && (
          <span className={`badge ${pinResult.data.serviceable ? "badge-ok" : "badge-danger"}`}>
            {pinResult.data.pincode}: {pinResult.data.serviceable ? "serviceable" : "not serviceable"}
          </span>
        )}
        {pinResult && !pinResult.loading && pinResult.error && (
          <span className="badge badge-warn">{pinResult.error}</span>
        )}
      </div>

      {error && <div role="alert" className="alert-err" style={{ marginBottom: 14 }}>{error}</div>}

      <div className="detail-grid" style={{ gridTemplateColumns: "1.25fr 0.75fr" }}>
        {/* Paginated NDR Table */}
        <div className="panel" style={{ overflow: "hidden" }}>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>awb</th>
                  <th>brand</th>
                  <th>reason</th>
                  <th>city / pin</th>
                  <th>cod</th>
                </tr>
              </thead>
              <tbody>
                {busy && events.length === 0 ? (
                  [1, 2, 3, 4, 5].map((n) => (
                    <tr key={n}><td colSpan="5"><div className="skel" style={{ height: 22 }} /></td></tr>
                  ))
                ) : (
                  events.map((ev) => (
                    <tr key={ev.ndr_id} onClick={() => inspectShipment(ev.awb)}>
                      <td className="mono" style={{ fontWeight: 600 }}>{ev.awb}</td>
                      <td>{ev.brand}</td>
                      <td><span className="badge badge-info">{ev.reason_code}</span></td>
                      <td className="mono dim" style={{ fontSize: 11.5 }}>{ev.address?.city} · {ev.address?.pincode}</td>
                      <td className="mono">₹{ev.cod_amount}</td>
                    </tr>
                  ))
                )}
                {!busy && events.length === 0 && (
                  <tr>
                    <td colSpan="5" style={{ textAlign: "center", padding: 36, color: "var(--ink-3)" }}>
                      Click <strong>Auto-Generate Key &amp; Load Feed</strong> to fetch live paginated NDR events.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <div className="pager">
            <span>Page {page}{total !== null ? ` · ${total.toLocaleString("en-IN")} total events` : ""}</span>
            <div style={{ display: "flex", gap: 6 }}>
              <button className="btn btn-sm" disabled={busy || page <= 1} onClick={() => loadPage(apiKey, page - 1)}>Prev</button>
              <button className="btn btn-sm" disabled={busy || !nextPage} onClick={() => loadPage(apiKey, nextPage)}>Next</button>
            </div>
          </div>
        </div>

        {/* Shipment Inspector */}
        <div className="glass-panel panel-pad">
          <h3 style={{ fontSize: 15, marginBottom: 10 }}>Shipment Inspector</h3>
          {!selected ? (
            <p className="dim" style={{ fontSize: 13 }}>Click any row on the left to fetch live <code>GET /v1/shipments/&#123;awb&#125;</code> status &amp; timeline.</p>
          ) : selected.loading ? (
            <div><div className="skel" style={{ height: 28, marginBottom: 10 }} /><div className="skel" style={{ height: 180 }} /></div>
          ) : selected.error ? (
            <div className="alert-err">{selected.error}</div>
          ) : (
            <div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
                <span className="mono" style={{ fontWeight: 700 }}>{selected.awb}</span>
                <span className="badge badge-ok">{selected.data.status}</span>
              </div>
              <pre className="code-box" style={{ maxHeight: 380 }}>{JSON.stringify(selected.data, null, 2)}</pre>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
