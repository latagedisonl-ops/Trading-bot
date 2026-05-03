import React, { useState } from "react";
import clsx from "clsx";
import { Power, Shield, AlertTriangle, Settings } from "lucide-react";
import { api } from "../utils/api";

export default function ControlPanel({ status, onRefresh, onOpenConfig }) {
  const [loading, setLoading] = useState(false);
  const running = status?.engine_running ?? false;
  const dryRun  = status?.dry_run ?? true;

  const toggleEngine = async () => {
    setLoading(true);
    try {
      if (running) {
        await api.stopEngine();
      } else {
        await api.startEngine();
      }
      setTimeout(onRefresh, 500);
    } catch (e) {
      alert("Engine control failed: " + e.message);
    } finally {
      setLoading(false);
    }
  };

  const toggleDryRun = async () => {
    setLoading(true);
    try {
      await api.setDryRun(!dryRun);
      setTimeout(onRefresh, 300);
    } catch (e) {
      alert("Mode toggle failed: " + e.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className={clsx(
      "rounded-xl p-5 border transition-colors",
      running
        ? "bg-dark-800 border-green-900/50"
        : "bg-dark-800 border-dark-600"
    )}>
      <div className="flex flex-wrap items-center justify-between gap-4">

        {/* Start / Stop */}
        <div className="flex items-center gap-4">
          <button
            onClick={toggleEngine}
            disabled={loading}
            className={clsx(
              "flex items-center gap-2 px-5 py-2.5 rounded-lg font-semibold text-sm transition-all disabled:opacity-50 shadow-lg",
              running
                ? "bg-red-600 hover:bg-red-700 text-white shadow-red-900/30"
                : "bg-green-600 hover:bg-green-700 text-white shadow-green-900/30"
            )}
          >
            <Power size={15} />
            {loading ? "…" : running ? "Stop Engine" : "Start Engine"}
          </button>

          <div className="flex items-center gap-2">
            <span className={clsx(
              "w-2.5 h-2.5 rounded-full flex-shrink-0",
              running ? "bg-green-400 animate-pulse" : "bg-red-500"
            )} />
            <div>
              <p className={clsx(
                "text-sm font-semibold leading-none",
                running ? "text-green-400" : "text-red-400"
              )}>
                {running ? "ENGINE RUNNING" : "ENGINE STOPPED"}
              </p>
              <p className="text-[10px] text-gray-500 mt-0.5 uppercase">
                {dryRun ? "Simulation mode" : "Live trading"}
              </p>
            </div>
          </div>
        </div>

        {/* Mode toggle + Config */}
        <div className="flex items-center gap-2">
          <button
            onClick={toggleDryRun}
            disabled={loading || running}
            title={running ? "Stop engine before changing mode" : "Switch between Dry Run and Live mode"}
            className={clsx(
              "flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold border transition-all",
              "disabled:opacity-40 disabled:cursor-not-allowed",
              dryRun
                ? "bg-yellow-900/30 text-yellow-400 border-yellow-800/40 hover:bg-yellow-900/50"
                : "bg-red-900/30 text-red-400 border-red-800/50 hover:bg-red-900/50"
            )}
          >
            {dryRun ? <Shield size={12} /> : <AlertTriangle size={12} />}
            {dryRun ? "DRY RUN" : "LIVE"}
          </button>

          <button
            onClick={onOpenConfig}
            className="flex items-center gap-1.5 px-3 py-2 bg-dark-700 hover:bg-dark-600 text-gray-300 rounded-lg text-xs font-medium border border-dark-600 transition-colors"
          >
            <Settings size={13} />
            Configure
          </button>
        </div>
      </div>

      {/* Quick risk summary row */}
      <div className="mt-4 grid grid-cols-2 sm:grid-cols-4 gap-2">
        {[
          { label: "Risk / Trade",  value: `${status?.risk_pct ?? 1}%` },
          { label: "Max Open",      value: status?.max_open_trades ?? 5 },
          { label: "Max Daily DD",  value: `${status?.max_dd_pct ?? 5}%` },
          { label: "Mode",          value: dryRun ? "Simulation" : "⚠ Live" },
        ].map((item) => (
          <div key={item.label} className="bg-dark-700 rounded-lg p-2 text-center">
            <p className="text-[10px] text-gray-500 uppercase tracking-wider">{item.label}</p>
            <p className="text-sm font-bold font-mono text-white mt-0.5">{item.value}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
