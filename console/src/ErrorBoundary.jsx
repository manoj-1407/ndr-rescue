import React from "react";

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, message: error?.message || "Unexpected rendering error" };
  }

  componentDidCatch(error, info) {
    console.error("UI ErrorBoundary caught:", error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="wrap" style={{ padding: "80px 24px", maxWidth: 600 }}>
          <div className="card card-pad">
            <span className="badge badge-danger" style={{ marginBottom: 12 }}>runtime error</span>
            <h1 style={{ fontSize: 24, marginBottom: 8 }}>Something went wrong on this screen.</h1>
            <p className="dim" style={{ margin: "0 0 16px" }}>
              Backend state and active conversations remain safe in PostgreSQL.
            </p>
            <pre className="code-box" style={{ marginBottom: 16 }}>{this.state.message}</pre>
            <div style={{ display: "flex", gap: 8 }}>
              <button className="btn btn-brand" onClick={() => window.location.reload()}>Reload page</button>
              <button className="btn" onClick={() => { this.setState({ hasError: false, message: "" }); window.location.href = "/"; }}>
                Back to overview
              </button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
