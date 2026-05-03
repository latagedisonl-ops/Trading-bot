import React, { useCallback, useEffect, useState } from "react";
import { TrendingUp, TrendingDown, BarChart3, Zap, DollarSign } from "lucide-react";

import Header from "./components/Header";
import StatCard from "./components/StatCard";
import PnLChart from "./components/PnLChart";
import TradeTable from "./components/TradeTable";
import SignalFeed from "./components/SignalFeed";
import StrategyPanel from "./components/StrategyPanel";
import ControlPanel from "./components/ControlPanel";
import ConfigDrawer from "./components/ConfigDrawer";
import { useLiveData } from "./hooks/useLiveData";
import { api } from "./utils/api";

export default function App() {
  const [status, setStatus]           = useState(null);
  const [configOpen, setConfigOpen]   = useState(false);
  const { liveData, connected }       = useLiveData();

  const refreshStatus = useCallback(() => {
    api.status().then(setStatus).catch(() => {});
  }, []);

  useEffect(() => {
    refreshStatus();
    const iv = setInterval(refreshStatus, 10_000);
    return () => clearInterval(iv);
  }, [refreshStatus]);

  const dailyPnl   = liveData?.daily_pnl ?? status?.daily_pnl ?? 0;
  const openTrades = liveData?.open_trades?.length ?? status?.open_trades ?? 0;
  const balance    = status?.balance;

  return (
    <div className="min-h-screen bg-dark-900">
      <Header connected={connected} dryRun={status?.dry_run} />

      <main className="max-w-screen-2xl mx-auto px-4 py-6 space-y-4">

        {/* Engine control bar */}
        <ControlPanel
          status={status}
          onRefresh={refreshStatus}
          onOpenConfig={() => setConfigOpen(true)}
        />

        {/* Stats */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <StatCard
            title="Account Balance"
            value={
              balance
                ? `$${Number(balance).toLocaleString("en-US", {
                    minimumFractionDigits: 2,
                    maximumFractionDigits: 2,
                  })}`
                : "—"
            }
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
          <SignalFeed />
        </div>

        {/* Strategy health */}
        <StrategyPanel status={status} />

        {/* Trade history */}
        <TradeTable liveData={liveData} />
      </main>

      {/* Config drawer */}
      <ConfigDrawer
        open={configOpen}
        onClose={() => setConfigOpen(false)}
        onSaved={refreshStatus}
      />
    </div>
  );
}
