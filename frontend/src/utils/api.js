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
  status:      ()                        => request("/api/status"),
  trades:      (params = {})             => request(`/api/trades?${new URLSearchParams(params)}`),
  trade:       (id)                      => request(`/api/trades/${id}`),
  closeTrade:  (id)                      => request(`/api/trades/${id}/close`, { method: "POST" }),
  signals:     (params = {})             => request(`/api/signals?${new URLSearchParams(params)}`),
  signal:      (id)                      => request(`/api/signals/${id}`),
  pending:     ()                        => request("/api/pending"),
  performance: (days = 30)               => request(`/api/performance?days=${days}`),
  livePrice:   (symbol, assetClass = "crypto") =>
    request(`/api/price/${encodeURIComponent(symbol)}?asset_class=${assetClass}`),
};

/**
 * createWebSocket returns a controller object with a `close()` method.
 * Internally handles exponential-back-off reconnect, but won't reconnect
 * after the caller has called close() (prevents leaks on component unmount).
 */
export function createWebSocket(onMessage, onError) {
  let ws = null;
  let closed = false;
  let retryDelay = 3000;
  let retryTimer = null;

  function connect() {
    if (closed) return;
    ws = new WebSocket(`${WS_BASE}/ws/live`);

    ws.onmessage = (e) => {
      try { onMessage(JSON.parse(e.data)); }
      catch { /* ignore malformed frames */ }
    };

    ws.onerror = () => {
      if (onError) onError();
    };

    ws.onclose = () => {
      if (closed) return;
      if (onError) onError();
      retryTimer = setTimeout(() => {
        retryDelay = Math.min(retryDelay * 1.5, 30_000); // cap at 30 s
        connect();
      }, retryDelay);
    };

    ws.onopen = () => {
      retryDelay = 3000; // reset back-off on successful connect
    };
  }

  connect();

  return {
    close() {
      closed = true;
      clearTimeout(retryTimer);
      if (ws) ws.close();
    },
  };
}
