const BASE = process.env.REACT_APP_API_URL || "http://localhost:8000";
const WS_BASE = BASE.replace(/^http/, "ws");

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) throw new Error(`API error ${res.status}: ${await res.text()}`);
  return res.json();
}

export const api = {
  // Dashboard data
  status:       ()           => request("/api/status"),
  trades:       (params={})  => request(`/api/trades?${new URLSearchParams(params)}`),
  trade:        (id)         => request(`/api/trades/${id}`),
  closeTrade:   (id)         => request(`/api/trades/${id}/close`, { method: "POST" }),
  signals:      (params={})  => request(`/api/signals?${new URLSearchParams(params)}`),
  performance:  (days=30)    => request(`/api/performance?days=${days}`),

  // Engine control
  startEngine:  ()           => request("/api/engine/start", { method: "POST" }),
  stopEngine:   ()           => request("/api/engine/stop",  { method: "POST" }),

  // Configuration
  getConfig:    ()           => request("/api/config"),
  updateConfig: (cfg)        => request("/api/config", {
    method: "POST",
    body: JSON.stringify(cfg),
  }),
  setDryRun:    (enabled)    => request("/api/config/dry-run", {
    method: "POST",
    body: JSON.stringify({ enabled }),
  }),
};

export function createWebSocket(onMessage, onError) {
  const ws = new WebSocket(`${WS_BASE}/ws/live`);
  ws.onmessage = (e) => {
    try { onMessage(JSON.parse(e.data)); }
    catch { /* ignore malformed frames */ }
  };
  ws.onerror = onError;
  ws.onclose = () => setTimeout(() => createWebSocket(onMessage, onError), 3000);
  return ws;
}
