import React from "react";
import clsx from "clsx";
import { Activity, Wifi, WifiOff } from "lucide-react";

export default function Header({ connected, dryRun }) {
  return (
    <header className="bg-dark-800 border-b border-dark-600 px-6 py-4 flex items-center justify-between">
      <div className="flex items-center gap-3">
        <div className="w-8 h-8 bg-gradient-to-br from-blue-500 to-purple-600 rounded-lg flex items-center justify-center">
          <Activity size={16} className="text-white" />
        </div>
        <div>
          <h1 className="text-base font-bold text-white tracking-tight">Alpha Bot</h1>
          <p className="text-[10px] text-gray-500 uppercase">Multi-Asset SMC/ICT System</p>
        </div>
      </div>

      <div className="flex items-center gap-3">
        {dryRun && (
          <span className="px-2 py-1 bg-yellow-900/40 text-yellow-400 rounded text-xs font-medium border border-yellow-800/40">
            DRY RUN
          </span>
        )}
        <span className={clsx(
          "flex items-center gap-1.5 text-xs px-2 py-1 rounded",
          connected
            ? "bg-green-900/30 text-green-400"
            : "bg-red-900/30 text-red-400"
        )}>
          {connected ? <Wifi size={12} /> : <WifiOff size={12} />}
          {connected ? "Live" : "Disconnected"}
        </span>
      </div>
    </header>
  );
}
