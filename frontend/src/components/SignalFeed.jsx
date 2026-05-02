import React, { useEffect, useState } from "react";
import clsx from "clsx";
import { Zap, CheckCircle } from "lucide-react";
import { api } from "../utils/api";

export default function SignalFeed() {
  const [signals, setSignals] = useState([]);

  useEffect(() => {
    api.signals({ limit: 20 }).then(setSignals).catch(() => {});
    const iv = setInterval(() => {
      api.signals({ limit: 20 }).then(setSignals).catch(() => {});
    }, 15_000);
    return () => clearInterval(iv);
  }, []);

  return (
    <div className="bg-dark-800 border border-dark-600 rounded-xl p-5">
      <h2 className="text-sm font-semibold text-gray-300 uppercase tracking-wider mb-4">
        Signal Feed
      </h2>
      {signals.length === 0 ? (
        <p className="text-gray-600 text-sm text-center py-6">Scanning for setups…</p>
      ) : (
        <ul className="space-y-2 max-h-72 overflow-y-auto pr-1">
          {signals.map((s) => {
            const confirmed = s.signal_type === "confirmed";
            return (
              <li key={s.id} className="bg-dark-700 rounded-lg p-3 text-xs">
                <div className="flex items-center justify-between mb-1">
                  <span className="flex items-center gap-1.5 font-semibold text-white">
                    {confirmed
                      ? <CheckCircle size={13} className="text-profit" />
                      : <Zap size={13} className="text-signal" />
                    }
                    {s.symbol}
                    <span className={clsx(
                      "ml-1 px-1.5 py-0.5 rounded text-[10px]",
                      s.direction === "long" ? "bg-profit/20 text-profit" : "bg-loss/20 text-loss"
                    )}>
                      {s.direction?.toUpperCase()}
                    </span>
                  </span>
                  <span className={clsx(
                    "px-1.5 py-0.5 rounded text-[10px]",
                    confirmed ? "bg-green-900/40 text-green-300" : "bg-yellow-900/40 text-yellow-300"
                  )}>
                    {s.signal_type}
                  </span>
                </div>
                <div className="flex gap-3 text-gray-400 font-mono">
                  <span>Entry <span className="text-gray-200">{s.entry_price?.toFixed(5)}</span></span>
                  <span>SL <span className="text-red-400">{s.suggested_sl?.toFixed(5)}</span></span>
                  <span>TP <span className="text-green-400">{s.suggested_tp?.toFixed(5)}</span></span>
                </div>
                <div className="mt-1 flex gap-3 text-gray-500">
                  <span>SMC:{s.smc_score?.toFixed(2)}</span>
                  <span>ICT:{s.ict_score?.toFixed(2)}</span>
                  <span>IND:{s.indicator_score?.toFixed(2)}</span>
                  <span className="ml-auto text-blue-400/70">{s.strategy}</span>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
