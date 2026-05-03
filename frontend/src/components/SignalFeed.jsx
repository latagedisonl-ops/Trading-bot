import React, { useEffect, useState, useCallback } from "react";
import clsx from "clsx";
import { Zap, CheckCircle, Clock, X, Target, TrendingUp, TrendingDown, AlertCircle } from "lucide-react";
import { api } from "../utils/api";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function timeAgo(iso) {
  const diff = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
  if (diff < 60)  return `${diff}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  return `${Math.floor(diff / 3600)}h ago`;
}

function parseNotes(notes) {
  if (!notes) return {};
  const result = {};
  const mp = notes.match(/market_price=([\d.]+)/);
  if (mp) result.marketPrice = parseFloat(mp[1]);
  const smcBias  = notes.match(/bias=(\w+)/);
  const smcBos   = notes.match(/bos=(True|False)/);
  const smcOb    = notes.match(/ob=(True|False)/);
  const smcFvg   = notes.match(/fvg=(True|False)/);
  const ictKz    = notes.match(/kz=([\w\s]+)\((True|False)\)/);
  const ictOte   = notes.match(/ote=(True|False)/);
  const indRsi   = notes.match(/rsi=([\d.]+)\((\w+)\)/);
  const indMacd  = notes.match(/macd=(\w+)/);
  const indTrend = notes.match(/trend=(\w+)/);
  result.smc = {
    bias:  smcBias?.[1],
    bos:   smcBos?.[1] === "True",
    ob:    smcOb?.[1]  === "True",
    fvg:   smcFvg?.[1] === "True",
  };
  result.ict = {
    killzone: ictKz?.[1]?.trim(),
    kzActive: ictKz?.[2] === "True",
    ote:      ictOte?.[1] === "True",
  };
  result.ind = {
    rsi:   indRsi   ? parseFloat(indRsi[1]) : null,
    rsiSig: indRsi?.[2],
    macd:  indMacd?.[1],
    trend: indTrend?.[1],
  };
  return result;
}

function ScoreBar({ label, value, color }) {
  return (
    <div className="flex items-center gap-2 text-xs">
      <span className="text-gray-500 w-8">{label}</span>
      <div className="flex-1 bg-dark-600 rounded-full h-1.5">
        <div
          className={clsx("h-1.5 rounded-full transition-all", color)}
          style={{ width: `${Math.round((value || 0) * 100)}%` }}
        />
      </div>
      <span className="text-gray-400 font-mono w-8 text-right">
        {(value || 0).toFixed(2)}
      </span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Price Ladder – visual entry/SL/TP gauge
// ---------------------------------------------------------------------------

function PriceLadder({ entry, sl, tp, currentPrice }) {
  const prices = [sl, entry, tp].filter(Boolean);
  const min = Math.min(...prices) * 0.9995;
  const max = Math.max(...prices) * 1.0005;
  const range = max - min;

  const pct = (p) => `${(((p - min) / range) * 100).toFixed(1)}%`;

  return (
    <div className="relative bg-dark-700 rounded-lg h-24 my-3 overflow-hidden">
      {/* TP */}
      {tp && (
        <div
          className="absolute left-0 right-0 border-t border-dashed border-profit/60 flex items-center"
          style={{ bottom: pct(tp) }}
        >
          <span className="text-[9px] text-profit ml-1 bg-dark-700 px-0.5">
            TP {tp?.toFixed(5)}
          </span>
        </div>
      )}
      {/* Entry */}
      {entry && (
        <div
          className="absolute left-0 right-0 border-t-2 border-blue-400 flex items-center"
          style={{ bottom: pct(entry) }}
        >
          <span className="text-[9px] text-blue-300 ml-1 bg-dark-700 px-0.5">
            Entry {entry?.toFixed(5)}
          </span>
        </div>
      )}
      {/* Current price */}
      {currentPrice && (
        <div
          className="absolute left-0 right-0 border-t border-white/40 flex items-center"
          style={{ bottom: pct(currentPrice) }}
        >
          <span className="text-[9px] text-white/60 ml-1 bg-dark-700 px-0.5">
            Now {currentPrice?.toFixed(5)}
          </span>
        </div>
      )}
      {/* SL */}
      {sl && (
        <div
          className="absolute left-0 right-0 border-t border-dashed border-loss/60 flex items-center"
          style={{ bottom: pct(sl) }}
        >
          <span className="text-[9px] text-loss ml-1 bg-dark-700 px-0.5">
            SL {sl?.toFixed(5)}
          </span>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Signal Detail Modal
// ---------------------------------------------------------------------------

function SignalModal({ signal, onClose, liveData }) {
  const parsed = parseNotes(signal.notes);
  const confirmed = signal.signal_type === "confirmed";

  // Try to get current price from WS heartbeat open_trades or parsed notes
  const currentPrice = parsed.marketPrice ?? null;

  const dirColor = signal.direction === "long" ? "text-profit" : "text-loss";
  const DirIcon  = signal.direction === "long" ? TrendingUp : TrendingDown;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="bg-dark-800 border border-dark-500 rounded-2xl p-6 w-full max-w-md mx-4 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between mb-4">
          <div>
            <div className="flex items-center gap-2">
              {confirmed
                ? <CheckCircle size={16} className="text-profit" />
                : <Zap size={16} className="text-signal" />}
              <span className="font-bold text-white text-lg">{signal.symbol}</span>
              <span className={clsx("font-semibold", dirColor)}>
                <DirIcon size={14} className="inline mr-0.5" />
                {signal.direction?.toUpperCase()}
              </span>
            </div>
            <div className="flex items-center gap-2 mt-1 text-xs text-gray-500">
              <Clock size={10} />
              <span>{timeAgo(signal.created_at)}</span>
              <span>·</span>
              <span className={clsx(
                "px-1.5 py-0.5 rounded",
                confirmed ? "bg-green-900/40 text-green-300" : "bg-yellow-900/40 text-yellow-300"
              )}>
                {signal.signal_type}
              </span>
              {signal.timeframe && (
                <>
                  <span>·</span>
                  <span className="text-gray-500">{signal.timeframe}</span>
                </>
              )}
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-lg hover:bg-dark-600 text-gray-400 transition-colors"
          >
            <X size={16} />
          </button>
        </div>

        {/* Strategy tag */}
        {signal.strategy && (
          <div className="mb-3">
            <span className="text-xs bg-blue-900/40 text-blue-300 px-2 py-1 rounded-md font-mono">
              {signal.strategy}
            </span>
          </div>
        )}

        {/* Price ladder */}
        <PriceLadder
          entry={signal.entry_price}
          sl={signal.suggested_sl}
          tp={signal.suggested_tp}
          currentPrice={currentPrice}
        />

        {/* Confidence scores */}
        <div className="space-y-2 mb-4">
          <div className="flex items-center justify-between text-xs text-gray-400 mb-1">
            <span>Confidence breakdown</span>
            <span className="font-bold text-white">{((signal.confidence || 0) * 100).toFixed(0)}%</span>
          </div>
          <ScoreBar label="SMC" value={signal.smc_score}       color="bg-blue-500" />
          <ScoreBar label="ICT" value={signal.ict_score}       color="bg-purple-500" />
          <ScoreBar label="IND" value={signal.indicator_score} color="bg-orange-500" />
        </div>

        {/* Parsed analysis */}
        {(parsed.smc || parsed.ict || parsed.ind) && (
          <div className="text-xs space-y-2 border-t border-dark-600 pt-3">
            {parsed.smc && (
              <div className="flex gap-3 flex-wrap">
                <span className="text-gray-500">SMC</span>
                <span className={parsed.smc.bias === "bullish" ? "text-profit" : "text-loss"}>
                  {parsed.smc.bias}
                </span>
                {parsed.smc.bos  && <span className="text-blue-400">BOS ✓</span>}
                {parsed.smc.ob   && <span className="text-yellow-400">OB ✓</span>}
                {parsed.smc.fvg  && <span className="text-orange-400">FVG ✓</span>}
              </div>
            )}
            {parsed.ict && parsed.ict.killzone && (
              <div className="flex gap-3 flex-wrap">
                <span className="text-gray-500">ICT</span>
                <span className={parsed.ict.kzActive ? "text-profit" : "text-gray-500"}>
                  {parsed.ict.killzone} {parsed.ict.kzActive ? "🟢" : "⚫"}
                </span>
                {parsed.ict.ote && <span className="text-purple-400">OTE zone ✓</span>}
              </div>
            )}
            {parsed.ind && (
              <div className="flex gap-3 flex-wrap">
                <span className="text-gray-500">IND</span>
                {parsed.ind.rsi != null && (
                  <span className={clsx(
                    parsed.ind.rsiSig === "oversold"   ? "text-profit" :
                    parsed.ind.rsiSig === "overbought" ? "text-loss"   : "text-gray-300"
                  )}>
                    RSI {parsed.ind.rsi?.toFixed(1)} ({parsed.ind.rsiSig})
                  </span>
                )}
                {parsed.ind.macd && (
                  <span className={parsed.ind.macd === "bullish" ? "text-profit" : "text-loss"}>
                    MACD {parsed.ind.macd}
                  </span>
                )}
                {parsed.ind.trend && (
                  <span className="text-gray-400">{parsed.ind.trend}</span>
                )}
              </div>
            )}
          </div>
        )}

        {/* Live price note */}
        <p className="text-[10px] text-gray-600 mt-3 text-center">
          Entry zone triggers when price reaches {signal.entry_price?.toFixed(5)} ± 0.1%
        </p>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Pending Entry Row
// ---------------------------------------------------------------------------

function PendingRow({ pending }) {
  const now = new Date();
  const exp = new Date(pending.expires_at);
  const minsLeft = Math.max(0, Math.round((exp - now) / 60000));
  const dirColor = pending.direction === "long" ? "text-profit" : "text-loss";

  return (
    <li className="bg-dark-700/60 border border-yellow-900/40 rounded-lg p-2.5 text-xs">
      <div className="flex items-center justify-between">
        <span className="flex items-center gap-1.5">
          <Target size={11} className="text-yellow-400" />
          <span className="font-semibold text-white">{pending.symbol}</span>
          <span className={clsx("font-medium", dirColor)}>{pending.direction?.toUpperCase()}</span>
        </span>
        <span className="text-yellow-500/80 flex items-center gap-1">
          <Clock size={9} />
          {minsLeft}m
        </span>
      </div>
      <div className="mt-1 font-mono text-gray-400 flex gap-2">
        <span>@ <span className="text-blue-300">{pending.entry_price?.toFixed(5)}</span></span>
        <span className="text-gray-600">tol ±{pending.tolerance_pct}%</span>
      </div>
    </li>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export default function SignalFeed({ liveData }) {
  const [signals,  setSignals]  = useState([]);
  const [pending,  setPending]  = useState([]);
  const [selected, setSelected] = useState(null);

  const refresh = useCallback(() => {
    api.signals({ limit: 20 }).then(setSignals).catch(() => {});
    api.pending().then(setPending).catch(() => {});
  }, []);

  useEffect(() => {
    refresh();
    const iv = setInterval(refresh, 10_000);
    return () => clearInterval(iv);
  }, [refresh]);

  // Inject new signals pushed via WebSocket
  useEffect(() => {
    if (liveData?.type === "signal") {
      setSignals((prev) => {
        const exists = prev.some((s) => s.id === liveData.id);
        if (exists) return prev;
        return [liveData, ...prev].slice(0, 20);
      });
    }
    if (liveData?.type === "heartbeat" && liveData.pending_entries) {
      setPending(liveData.pending_entries);
    }
  }, [liveData]);

  return (
    <>
      {selected && (
        <SignalModal
          signal={selected}
          onClose={() => setSelected(null)}
          liveData={liveData}
        />
      )}

      <div className="bg-dark-800 border border-dark-600 rounded-xl p-5 flex flex-col gap-4">
        {/* ---- Pending Entries ---- */}
        {pending.length > 0 && (
          <div>
            <h3 className="text-xs font-semibold text-yellow-400/80 uppercase tracking-wider mb-2 flex items-center gap-1.5">
              <Target size={11} />
              Waiting for Entry ({pending.length})
            </h3>
            <ul className="space-y-1.5">
              {pending.map((p, i) => (
                <PendingRow key={p.symbol ?? i} pending={p} />
              ))}
            </ul>
          </div>
        )}

        {/* ---- Signal Feed ---- */}
        <div>
          <h2 className="text-sm font-semibold text-gray-300 uppercase tracking-wider mb-3">
            Signal Feed
          </h2>
          {signals.length === 0 ? (
            <p className="text-gray-600 text-sm text-center py-6">Scanning for setups…</p>
          ) : (
            <ul className="space-y-2 max-h-72 overflow-y-auto pr-1">
              {signals.map((s) => {
                const confirmed = s.signal_type === "confirmed";
                return (
                  <li
                    key={s.id}
                    onClick={() => setSelected(s)}
                    className="bg-dark-700 rounded-lg p-3 text-xs cursor-pointer hover:bg-dark-600 hover:border-dark-500 border border-transparent transition-all"
                  >
                    <div className="flex items-center justify-between mb-1">
                      <span className="flex items-center gap-1.5 font-semibold text-white">
                        {confirmed
                          ? <CheckCircle size={13} className="text-profit" />
                          : <Zap size={13} className="text-signal" />}
                        {s.symbol}
                        <span className={clsx(
                          "ml-1 px-1.5 py-0.5 rounded text-[10px]",
                          s.direction === "long"
                            ? "bg-profit/20 text-profit"
                            : "bg-loss/20 text-loss"
                        )}>
                          {s.direction?.toUpperCase()}
                        </span>
                      </span>
                      <div className="flex items-center gap-2">
                        <span className="text-gray-600 flex items-center gap-0.5">
                          <Clock size={9} />
                          {timeAgo(s.created_at)}
                        </span>
                        <span className={clsx(
                          "px-1.5 py-0.5 rounded text-[10px]",
                          confirmed
                            ? "bg-green-900/40 text-green-300"
                            : "bg-yellow-900/40 text-yellow-300"
                        )}>
                          {s.signal_type}
                        </span>
                      </div>
                    </div>
                    <div className="flex gap-3 text-gray-400 font-mono">
                      <span>
                        Entry <span className="text-gray-200">{s.entry_price?.toFixed(5)}</span>
                      </span>
                      <span>
                        SL <span className="text-red-400">{s.suggested_sl?.toFixed(5)}</span>
                      </span>
                      <span>
                        TP <span className="text-green-400">{s.suggested_tp?.toFixed(5)}</span>
                      </span>
                    </div>
                    <div className="mt-1 flex gap-3 text-gray-500">
                      <span>SMC:{s.smc_score?.toFixed(2)}</span>
                      <span>ICT:{s.ict_score?.toFixed(2)}</span>
                      <span>IND:{s.indicator_score?.toFixed(2)}</span>
                      <span className="ml-auto text-blue-400/70 truncate max-w-[8rem]">
                        {s.strategy}
                      </span>
                    </div>
                    <p className="mt-1 text-gray-600 text-[10px]">Click to view full setup ↗</p>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </>
  );
}
