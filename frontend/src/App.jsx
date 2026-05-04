import React, { useEffect, useState } from "react";
import { TrendingUp, TrendingDown, BarChart3, Zap, DollarSign } from "lucide-react";

import Header from "./components/Header";
import StatCard from "./components/StatCard";
import PnLChart from "./components/PnLChart";
import TradeTable from "./components/TradeTable";
import SignalFeed from "./components/SignalFeed";
import StrategyPanel from "./components/StrategyPanel";
import { useLiveData } from "./hooks/useLiveData";
import { api } from "./utils/api";

export default function App() {
  const [status, setStatus] = useState(null);
  const { liveData, connected } = useLiveData();

  useEffect(() => {
    api.status().then(setStatus).catch(() => {});
    const iv = setInterval(() => api.status().then(setStatus).catch(() => {}), 10_000);
    return () => clearInterval(iv);
  }, []);

  const dailyPnl = liveData?.daily_pnl ?? status?.daily_pnl ?? 0;
  const openTrades = liveData?.open_trades?.length ?? status?.open_trades ?? 0;
  const balance = status?.balance;

  return (
    <div className="min-h-screen bg-dark-900">
      <Header connected={connected} dryRun={status?.dry_run} />

      <main className="max-w-screen-2xl mx-auto px-4 py-6 space-y-6">
        {/* Stat row */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <StatCard
            title="Account Balance"
            value={balance ? `$${Number(balance).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : "—"}
            icon={DollarSign}
            color="text-white"
          />
          <StatCard
            title="Daily PnL"
            value={`${dailyPnl >= 0 ? "+" : ""}${dailyPnl?.toFixed(4)}`}
            icon={dailyPnl >= 0 ? TrendingUp : TrendingDown}
            color={dailyPnl >= 0 ? "text-profit" : "text-loss"}
            sub={dailyPnl >= 0 ? "Profitable day" : "In drawdown"}
          />
          <StatCard
            title="Open Trades"
            value={openTrades}
            icon={BarChart3}
            color={openTrades > 0 ? "text-blue-400" : "text-gray-400"}
            sub={`Max: ${status?.max_open_trades ?? "—"}`}
          />
          <StatCard
            title="Active Signals"
            value={liveData?.type === "signal" ? "⚡ NEW" : "Scanning"}
            icon={Zap}
            color="text-signal"
            sub="SMC + ICT + Indicators"
          />
        </div>

        {/* Charts row */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2">
            <PnLChart />
          </div>
          <SignalFeed liveData={liveData} />
        </div>

        {/* Strategy panel */}
        <StrategyPanel status={status} />

        {/* Trades */}
        <TradeTable liveData={liveData} />
      </main>
    </div>
  );
}
