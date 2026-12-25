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
    // Keep console logging clean for debugging without crashing silently
    console.error("UI ErrorBoundary caught:", error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="wrap" style={{ padding: "80px 24px", maxWidth: 620 }}>
          <div className="panel panel-pad">
            <span className="badge badge-danger" style={{ marginBottom: 14 }}>runtime error</span>
            <h1 style={{ fontSize: 26, marginBottom: 8 }}>Something went wrong on this screen.</h1>
            <p className="dim" style={{ margin: "0 0 18px" }}>
              Your backend data and active conversations are safe in PostgreSQL. Reload this view or return to the overview.
            </p>
            <pre className="code-box" style={{ marginBottom: 18 }}>{this.state.message}</pre>
            <div style={{ display: "flex", gap: 10 }}>
              <button className="btn btn-ink" onClick={() => window.location.reload()}>Reload page</button>
              <button className="btn" onClick={() => { this.setState({ hasError: false, message: "" }); window.location.hash = "#/"; }}>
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
