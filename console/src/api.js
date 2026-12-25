export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export async function api(path, { method = "GET", body } = {}) {
  const res = await fetch(`/api/ops${path}`, {
    method,
    credentials: "same-origin",
    headers: body !== undefined ? { "Content-Type": "application/json" } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    throw new ApiError(res.status, (data && data.detail) || res.statusText || "Request failed");
  }
  return data;
}

export async function fetchPublicStatus() {
  const res = await fetch("/api/status");
  if (!res.ok) throw new Error("status unavailable");
  return res.json();
}

export async function fetchEvalSummary() {
  const res = await fetch("/api/eval-summary");
  if (!res.ok) throw new Error("eval summary unavailable");
  return res.json();
}

export async function fetchTemplates() {
  const res = await fetch("/api/templates");
  if (!res.ok) throw new Error("templates unavailable");
  return res.json();
}

export async function inspectMessage(text) {
  const res = await fetch("/api/playground/inspect", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  if (!res.ok) throw new Error("playground unavailable");
  return res.json();
}

export async function evalStart(awb, tmsApiKey) {
  const t0 = performance.now();
  const res = await fetch("/api/eval/conversations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ awb, tms_api_key: tmsApiKey }),
  });
  const ms = Math.round(performance.now() - t0);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, data.detail || res.statusText);
  return { data, ms };
}

export async function evalMessage(conversationId, text) {
  const t0 = performance.now();
  const res = await fetch(`/api/eval/conversations/${encodeURIComponent(conversationId)}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  const ms = Math.round(performance.now() - t0);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, data.detail || res.statusText);
  return { data, ms };
}
