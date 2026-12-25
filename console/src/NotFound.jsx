import React from "react";

export default function NotFound({ onGoHome }) {
  return (
    <div className="wrap" style={{ padding: "90px 24px", maxWidth: 560, textAlign: "center" }}>
      <div className="panel panel-pad" style={{ padding: "40px 28px" }}>
        <span className="mono" style={{ fontSize: 12, color: "var(--accent)", fontWeight: 600 }}>ERROR 404</span>
        <h1 style={{ fontSize: 32, margin: "10px 0 8px" }}>Page not found</h1>
        <p className="dim" style={{ margin: "0 0 22px" }}>
          This route does not exist in the NDR Rescue console.
        </p>
        <button className="btn btn-ink" onClick={onGoHome}>Return to overview</button>
      </div>
    </div>
  );
}
