import React from "react";
import {
  RadarChart, PolarGrid, PolarAngleAxis, Radar, ResponsiveContainer, Tooltip,
  BarChart, Bar, XAxis, YAxis, CartesianGrid,
} from "recharts";

export default function StrategyPanel({ status }) {
  const radarData = [
    { subject: "SMC",       A: 0 },
    { subject: "ICT",       A: 0 },
    { subject: "RSI",       A: 0 },
    { subject: "MACD",      A: 0 },
    { subject: "Vol Prof",  A: 0 },
    { subject: "Structure", A: 0 },
  ];

  const winLossData = [
    { name: "Win Rate",  value: 0 },
    { name: "Avg R:R",   value: 0 },
    { name: "Open",      value: status?.open_trades ?? 0 },
  ];

  return (
    <div className="bg-dark-800 border border-dark-600 rounded-xl p-5">
      <h2 className="text-sm font-semibold text-gray-300 uppercase tracking-wider mb-4">
        Strategy Health
      </h2>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        {/* Radar */}
        <div>
          <p className="text-xs text-gray-500 mb-2 text-center">Module Scores (live)</p>
          <ResponsiveContainer width="100%" height={160}>
            <RadarChart data={radarData}>
              <PolarGrid stroke="#374151" />
              <PolarAngleAxis dataKey="subject" tick={{ fontSize: 10, fill: "#9ca3af" }} />
              <Tooltip
                contentStyle={{ background: "#1f2937", border: "none", fontSize: 11 }}
                labelStyle={{ color: "#d1d5db" }}
              />
              <Radar name="Score" dataKey="A" stroke="#3b82f6" fill="#3b82f6" fillOpacity={0.3} />
            </RadarChart>
          </ResponsiveContainer>
        </div>

        {/* Bar chart */}
        <div>
          <p className="text-xs text-gray-500 mb-2 text-center">Performance Metrics</p>
          <ResponsiveContainer width="100%" height={160}>
            <BarChart data={winLossData} margin={{ left: -20 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
              <XAxis dataKey="name" tick={{ fontSize: 10, fill: "#6b7280" }} />
              <YAxis tick={{ fontSize: 10, fill: "#6b7280" }} />
              <Tooltip
                contentStyle={{ background: "#1f2937", border: "none", fontSize: 11 }}
              />
              <Bar dataKey="value" fill="#6366f1" radius={[3, 3, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Config summary */}
      <div className="mt-4 grid grid-cols-2 sm:grid-cols-4 gap-2">
        {[
          { label: "Mode",    value: status?.dry_run ? "DRY RUN" : "LIVE" },
          { label: "Open",    value: status?.open_trades ?? "—" },
          { label: "DailyPnL", value: status?.daily_pnl !== undefined ? `${status.daily_pnl >= 0 ? "+" : ""}${status.daily_pnl?.toFixed(2)}` : "—" },
          { label: "Balance", value: status?.balance ? `$${Number(status.balance).toLocaleString()}` : "—" },
        ].map((item) => (
          <div key={item.label} className="bg-dark-700 rounded-lg p-2 text-center">
            <p className="text-[10px] text-gray-500 uppercase">{item.label}</p>
            <p className="text-sm font-bold font-mono text-white mt-0.5">{item.value}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
