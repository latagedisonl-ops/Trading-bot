import React, { useCallback, useEffect, useState } from "react";
import clsx from "clsx";
import { X } from "lucide-react";
import { api } from "../utils/api";

const badge = (status) => {
  const map = {
    open:          "bg-blue-900/50 text-blue-300",
    closed_tp:     "bg-green-900/50 text-green-300",
    closed_sl:     "bg-red-900/50 text-red-300",
    closed_manual: "bg-yellow-900/50 text-yellow-300",
    pending:       "bg-gray-700 text-gray-400",
  };
  return map[status] || "bg-gray-700 text-gray-400";
};

export default function TradeTable({ liveData }) {
  const [trades,  setTrades]  = useState([]);
  const [filter,  setFilter]  = useState("all");
  const [loading, setLoading] = useState(true);
  const [closing, setClosing] = useState(null);

  const load = useCallback(() => {
    const params = filter !== "all" ? { status: filter } : {};
    api.trades(params)
      .then((t) => { setTrades(t); setLoading(false); })
      .catch(() => setLoading(false));
  }, [filter]);

  useEffect(() => { load(); }, [load]);

  // Refresh open-trade row whenever the backend sends a heartbeat
  useEffect(() => {
    if (liveData?.type === "heartbeat" || liveData?.type === "trade_opened" || liveData?.type === "trade_closed") {
      load();
    }
  }, [liveData, load]);

  const handleClose = async (id) => {
    setClosing(id);
    try {
      await api.closeTrade(id);
      load();
    } catch (e) {
      alert("Failed to close trade: " + e.message);
    } finally {
      setClosing(null);
    }
  };

  const filters = ["all", "open", "closed_tp", "closed_sl"];

  return (
    <div className="bg-dark-800 border border-dark-600 rounded-xl p-5">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-semibold text-gray-300 uppercase tracking-wider">Trades</h2>
        <div className="flex gap-1">
          {filters.map((f) => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className={clsx(
                "px-2 py-0.5 rounded text-xs capitalize transition-colors",
                filter === f
                  ? "bg-blue-600 text-white"
                  : "bg-dark-700 text-gray-400 hover:bg-dark-600"
              )}
            >
              {f.replace(/_/g, " ")}
            </button>
          ))}
        </div>
      </div>

      {loading ? (
        <p className="text-gray-500 text-sm py-8 text-center">Loading…</p>
      ) : trades.length === 0 ? (
        <p className="text-gray-600 text-sm py-8 text-center">No trades found</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono">
            <thead>
              <tr className="text-gray-500 border-b border-dark-600">
                {["Symbol", "Dir", "Status", "Entry", "SL", "TP", "Size", "PnL", "Strategy", ""].map((h) => (
                  <th key={h} className="pb-2 text-left pr-3 font-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {trades.map((t) => {
                const pnlPos = t.pnl !== null && t.pnl >= 0;
                return (
                  <tr key={t.id} className="border-b border-dark-700/50 hover:bg-dark-700/30 transition-colors">
                    <td className="py-2 pr-3 font-semibold text-white">{t.symbol}</td>
                    <td className={clsx("pr-3", t.direction === "long" ? "text-profit" : "text-loss")}>
                      {t.direction?.toUpperCase()}
                    </td>
                    <td className="pr-3">
                      <span className={clsx("px-1.5 py-0.5 rounded text-[10px]", badge(t.status))}>
                        {t.status?.replace(/_/g, " ")}
                      </span>
                    </td>
                    <td className="pr-3 text-gray-300">{t.entry_price?.toFixed(5)}</td>
                    <td className="pr-3 text-red-400">{t.stop_loss?.toFixed(5)}</td>
                    <td className="pr-3 text-green-400">{t.take_profit?.toFixed(5)}</td>
                    <td className="pr-3 text-gray-400">{t.position_size}</td>
                    <td className={clsx("pr-3 font-bold", t.pnl === null ? "text-gray-600" : pnlPos ? "text-profit" : "text-loss")}>
                      {t.pnl !== null ? `${pnlPos ? "+" : ""}${t.pnl?.toFixed(4)}` : "—"}
                    </td>
                    <td className="pr-3 text-blue-400/80">{t.strategy || "—"}</td>
                    <td>
                      {t.status === "open" && (
                        <button
                          onClick={() => handleClose(t.id)}
                          disabled={closing === t.id}
                          className="p-1 rounded hover:bg-red-900/40 text-red-400 transition-colors disabled:opacity-40"
                          title="Manual close"
                        >
                          <X size={12} />
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
