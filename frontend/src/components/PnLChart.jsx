import React, { useEffect, useState } from "react";
import {
  AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, ReferenceLine,
} from "recharts";
import { api } from "../utils/api";

const CustomTooltip = ({ active, payload, label }) => {
  if (!active || !payload?.length) return null;
  const v = payload[0].value;
  return (
    <div className="bg-dark-700 border border-dark-600 rounded-lg p-3 text-xs">
      <p className="text-gray-400 mb-1">{label}</p>
      <p className={v >= 0 ? "text-profit font-bold" : "text-loss font-bold"}>
        PnL: {v >= 0 ? "+" : ""}{v?.toFixed(4)}
      </p>
    </div>
  );
};

export default function PnLChart() {
  const [data, setData] = useState([]);

  useEffect(() => {
    api.performance(30).then((rows) => {
      const sorted = [...rows].reverse();
      setData(sorted.map((r) => ({
        date: r.date.slice(5),   // MM-DD
        pnl: r.pnl,
        wr: r.win_rate ? Math.round(r.win_rate * 100) : 0,
      })));
    }).catch(() => {
      // Seed with synthetic data for demo
      const now = new Date();
      const demo = Array.from({ length: 20 }, (_, i) => {
        const d = new Date(now);
        d.setDate(d.getDate() - (19 - i));
        return {
          date: `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`,
          pnl: (Math.random() - 0.42) * 200,
        };
      });
      setData(demo);
    });
  }, []);

  const hasData = data.length > 0;

  return (
    <div className="bg-dark-800 border border-dark-600 rounded-xl p-5">
      <h2 className="text-sm font-semibold text-gray-300 mb-4 uppercase tracking-wider">
        Daily PnL — Last 30 Days
      </h2>
      {hasData ? (
        <ResponsiveContainer width="100%" height={220}>
          <AreaChart data={data} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="pnlGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor="#10b981" stopOpacity={0.25} />
                <stop offset="95%" stopColor="#10b981" stopOpacity={0.02} />
              </linearGradient>
              <linearGradient id="pnlLoss" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor="#ef4444" stopOpacity={0.25} />
                <stop offset="95%" stopColor="#ef4444" stopOpacity={0.02} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
            <XAxis dataKey="date" tick={{ fontSize: 10, fill: "#6b7280" }} />
            <YAxis tick={{ fontSize: 10, fill: "#6b7280" }} width={52} />
            <Tooltip content={<CustomTooltip />} />
            <ReferenceLine y={0} stroke="#374151" strokeDasharray="4 4" />
            <Area
              type="monotone"
              dataKey="pnl"
              stroke="#10b981"
              strokeWidth={2}
              fill="url(#pnlGrad)"
              dot={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      ) : (
        <div className="h-[220px] flex items-center justify-center text-gray-600 text-sm">
          No performance data yet
        </div>
      )}
    </div>
  );
}
