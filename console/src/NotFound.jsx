import React from "react";

export default function NotFound({ onGoHome }) {
  return (
    <div className="workspace-content" style={{ maxWidth: 560, paddingTop: 80, textAlign: "center" }}>
      <div className="card card-pad" style={{ padding: "40px 28px" }}>
        <span className="badge badge-danger" style={{ marginBottom: 12 }}>404</span>
        <h1 style={{ fontSize: 28, marginBottom: 8 }}>Page not found</h1>
        <p className="dim" style={{ margin: "0 0 22px" }}>
          This URL does not match any route in Dellivery NDR Rescue.
        </p>
        <button className="btn btn-brand" onClick={onGoHome}>Return to Overview</button>
      </div>
    </div>
  );
}
