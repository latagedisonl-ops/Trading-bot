import React, { useEffect, useState, useCallback, useMemo, useRef } from "react";
import clsx from "clsx";
import {
  Zap, CheckCircle, Clock, X, Target,
  TrendingUp, TrendingDown, Activity, Radio,
} from "lucide-react";
import { api } from "../utils/api";

// ---------------------------------------------------------------------------
// Utilities
// ---------------------------------------------------------------------------

function timeAgo(iso) {
  const secs = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
  if (secs < 60)   return `${secs}s ago`;
  if (secs < 3600) return `${Math.floor(secs / 60)}m ago`;
  return `${Math.floor(secs / 3600)}h ago`;
}

function fmtTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function fmtDateTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString([], {
    month: "short", day: "numeric",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

function distPct(price, entry) {
  if (!price || !entry) return null;
  return ((price - entry) / entry) * 100;
}

function parseNotes(notes) {
  if (!notes) return {};
  const result = {};

  const mp = notes.match(/market_price=([\d.]+)/);
  if (mp) result.marketPrice = parseFloat(mp[1]);

  result.smc = {
    bias: notes.match(/bias=(\w+)/)?.[1],
    bos:  notes.includes("bos=True"),
    ob:   notes.includes("ob=True"),
    fvg:  notes.includes("fvg=True"),
  };
  const kz = notes.match(/kz=([\w\s]+)\((True|False)\)/);
  result.ict = {
    killzone: kz?.[1]?.trim(),
    kzActive: kz?.[2] === "True",
    ote:      notes.includes("ote=True"),
  };
  const rsiM = notes.match(/rsi=([\d.]+)\((\w+)\)/);
  result.ind = {
    rsi:    rsiM ? parseFloat(rsiM[1]) : null,
    rsiSig: rsiM?.[2],
    macd:   notes.match(/macd=(\w+)/)?.[1],
    trend:  notes.match(/trend=(\w+)/)?.[1],
  };
  return result;
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function ScoreBar({ label, value, color }) {
  return (
    <div className="flex items-center gap-2 text-xs">
      <span className="text-gray-500 w-8 shrink-0">{label}</span>
      <div className="flex-1 bg-dark-600 rounded-full h-1.5 overflow-hidden">
        <div
          className={clsx("h-full rounded-full transition-all duration-300", color)}
          style={{ width: `${Math.round((value ?? 0) * 100)}%` }}
        />
      </div>
      <span className="text-gray-400 font-mono w-8 text-right tabular-nums">
        {(value ?? 0).toFixed(2)}
      </span>
    </div>
  );
}

function PriceLadder({ entry, sl, tp, currentPrice }) {
  const valid = [sl, entry, tp].filter(Boolean);
  if (valid.length < 2) return null;

  const allPrices = currentPrice ? [...valid, currentPrice] : valid;
  const raw_min = Math.min(...allPrices);
  const raw_max = Math.max(...allPrices);
  const pad = (raw_max - raw_min) * 0.15 || raw_min * 0.001;
  const min = raw_min - pad;
  const max = raw_max + pad;
  const range = max - min || 1;

  const pct = (p) => `${(((p - min) / range) * 100).toFixed(2)}%`;

  return (
    <div className="relative bg-dark-700 rounded-lg h-32 my-3 overflow-hidden select-none">
      {tp && (
        <LevelLine pos={pct(tp)} label={`TP  ${tp?.toFixed(5)}`} cls="border-profit/70 text-profit" />
      )}
      {entry && (
        <LevelLine pos={pct(entry)} label={`Entry  ${entry?.toFixed(5)}`} cls="border-blue-400 border-2 text-blue-300 font-semibold" />
      )}
      {currentPrice && (
        <LevelLine
          pos={pct(currentPrice)}
          label={`Live  ${currentPrice?.toFixed(5)}`}
          cls="border-white/60 text-white/70"
          dashed={false}
        />
      )}
      {sl && (
        <LevelLine pos={pct(sl)} label={`SL  ${sl?.toFixed(5)}`} cls="border-loss/70 text-loss" />
      )}
    </div>
  );
}

function LevelLine({ pos, label, cls, dashed = true }) {
  return (
    <div
      className={clsx(
        "absolute left-0 right-0 flex items-center",
        dashed ? "border-t border-dashed" : "border-t-2",
        cls,
      )}
      style={{ bottom: pos }}
    >
      <span className={clsx("text-[9px] ml-1.5 px-0.5 bg-dark-700 leading-none", cls.replace(/border[^\s]*/g, ""))}>
        {label}
      </span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Signal Detail Modal  (fetches live price on mount, refreshes every 5 s)
// ---------------------------------------------------------------------------

function SignalModal({ signal, onClose }) {
  const parsed = useMemo(() => parseNotes(signal.notes), [signal.notes]);
  const confirmed = signal.signal_type === "confirmed";
  const DirIcon   = signal.direction === "long" ? TrendingUp : TrendingDown;
  const dirColor  = signal.direction === "long" ? "text-profit" : "text-loss";

  // Start with the price captured at signal-generation time, then fetch live
  const [livePrice, setLivePrice] = useState(parsed.marketPrice ?? null);
  const [priceAge,  setPriceAge]  = useState(null);   // ms since last fetch
  const [fetching,  setFetching]  = useState(false);
  const fetchedAt   = useRef(null);
  const fetchingRef = useRef(false); // ref guard prevents overlapping fetches

  const fetchPrice = useCallback(async () => {
    if (fetchingRef.current) return;
    fetchingRef.current = true;
    setFetching(true);
    try {
      const data = await api.livePrice(signal.symbol, signal.asset_class || "crypto");
      setLivePrice(data.price);
      fetchedAt.current = Date.now();
      setPriceAge(0);
    } catch { /* keep last known price */ }
    fetchingRef.current = false;
    setFetching(false);
  }, [signal.symbol, signal.asset_class]);

  useEffect(() => {
    fetchPrice();
    const iv = setInterval(fetchPrice, 5000);
    // age counter (updates every second for the freshness indicator)
    const ageIv = setInterval(() => {
      if (fetchedAt.current) setPriceAge(Date.now() - fetchedAt.current);
    }, 1000);
    return () => { clearInterval(iv); clearInterval(ageIv); };
  }, [fetchPrice]);

  const dist = distPct(livePrice, signal.entry_price);
  const nearEntry = dist !== null && Math.abs(dist) < 0.1;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4"
      onClick={onClose}
    >
      <div
        className="bg-dark-800 border border-dark-500 rounded-2xl p-6 w-full max-w-md shadow-2xl overflow-y-auto max-h-[90vh]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* ── Header ── */}
        <div className="flex items-start justify-between mb-4">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              {confirmed
                ? <CheckCircle size={15} className="text-profit shrink-0" />
                : <Zap size={15} className="text-signal shrink-0" />}
              <span className="font-bold text-white text-lg">{signal.symbol}</span>
              <span className={clsx("flex items-center gap-0.5 font-semibold text-sm", dirColor)}>
                <DirIcon size={13} />
                {signal.direction?.toUpperCase()}
              </span>
              <span className={clsx(
                "px-1.5 py-0.5 rounded text-[10px]",
                confirmed ? "bg-green-900/40 text-green-300" : "bg-yellow-900/40 text-yellow-300",
              )}>
                {signal.signal_type}
              </span>
            </div>

            {/* Timestamps */}
            <div className="flex items-center gap-2 mt-1 text-xs text-gray-500">
              <Clock size={10} />
              <span className="tabular-nums">{fmtDateTime(signal.created_at)}</span>
              <span className="text-gray-700">·</span>
              <span className="text-gray-600">{timeAgo(signal.created_at)}</span>
              {signal.timeframe && <><span className="text-gray-700">·</span><span>{signal.timeframe}</span></>}
              {signal.asset_class && <><span className="text-gray-700">·</span><span className="capitalize">{signal.asset_class}</span></>}
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-dark-600 text-gray-400 transition-colors shrink-0"
          >
            <X size={15} />
          </button>
        </div>

        {/* ── Live price strip ── */}
        <div className="flex items-center gap-2 mb-3 flex-wrap">
          {signal.strategy && (
            <span className="text-xs bg-blue-900/40 text-blue-300 px-2 py-1 rounded-md font-mono">
              {signal.strategy}
            </span>
          )}

          {livePrice != null ? (
            <span className={clsx(
              "flex items-center gap-1 text-xs px-2 py-1 rounded-md font-mono",
              nearEntry
                ? "bg-yellow-900/40 text-yellow-300 animate-pulse"
                : "bg-dark-600 text-gray-300",
            )}>
              <Radio size={9} className={fetching ? "animate-ping" : ""} />
              {livePrice.toFixed(5)}
              {priceAge != null && (
                <span className="text-gray-600 ml-1">{Math.round(priceAge / 1000)}s</span>
              )}
            </span>
          ) : (
            <span className="text-xs text-gray-600 px-2 py-1 animate-pulse">fetching price…</span>
          )}

          {nearEntry && (
            <span className="flex items-center gap-1 text-xs bg-yellow-900/40 text-yellow-300 px-2 py-1 rounded-md animate-pulse">
              <Activity size={10} /> AT ENTRY ZONE
            </span>
          )}

          {livePrice != null && dist !== null && (
            <span className={clsx(
              "text-xs px-2 py-1 rounded-md font-mono",
              Math.abs(dist) < 0.1
                ? "bg-yellow-900/40 text-yellow-300"
                : dist < 0
                ? "bg-profit/10 text-profit"
                : "bg-loss/10 text-loss",
            )}>
              {dist > 0 ? "+" : ""}{dist.toFixed(3)}% from entry
            </span>
          )}
        </div>

        {/* ── Price ladder ── */}
        <PriceLadder
          entry={signal.entry_price}
          sl={signal.suggested_sl}
          tp={signal.suggested_tp}
          currentPrice={livePrice}
        />

        {/* ── Confidence scores ── */}
        <div className="space-y-2 mb-4">
          <div className="flex items-center justify-between text-xs text-gray-400 mb-1">
            <span>Confidence breakdown</span>
            <span className="font-bold text-white tabular-nums">
              {((signal.confidence ?? 0) * 100).toFixed(0)}%
            </span>
          </div>
          <ScoreBar label="SMC" value={signal.smc_score}       color="bg-blue-500" />
          <ScoreBar label="ICT" value={signal.ict_score}       color="bg-purple-500" />
          <ScoreBar label="IND" value={signal.indicator_score} color="bg-amber-500" />
        </div>

        {/* ── Parsed analysis ── */}
        {(parsed.smc || parsed.ict || parsed.ind) && (
          <div className="text-xs space-y-2 border-t border-dark-600 pt-3">
            {parsed.smc?.bias && (
              <div className="flex gap-2 flex-wrap items-center">
                <span className="text-gray-500 w-8">SMC</span>
                <span className={parsed.smc.bias === "bullish" ? "text-profit" : "text-loss"}>
                  {parsed.smc.bias}
                </span>
                {parsed.smc.bos && <span className="bg-blue-900/30 text-blue-400 px-1 rounded">BOS</span>}
                {parsed.smc.ob  && <span className="bg-yellow-900/30 text-yellow-400 px-1 rounded">OB</span>}
                {parsed.smc.fvg && <span className="bg-orange-900/30 text-orange-400 px-1 rounded">FVG</span>}
              </div>
            )}
            {parsed.ict?.killzone && (
              <div className="flex gap-2 flex-wrap items-center">
                <span className="text-gray-500 w-8">ICT</span>
                <span className={clsx(
                  "px-1 rounded",
                  parsed.ict.kzActive ? "bg-green-900/30 text-green-400" : "text-gray-500",
                )}>
                  {parsed.ict.killzone}{parsed.ict.kzActive ? " 🟢" : ""}
                </span>
                {parsed.ict.ote && (
                  <span className="bg-purple-900/30 text-purple-400 px-1 rounded">OTE zone</span>
                )}
              </div>
            )}
            {parsed.ind?.rsi != null && (
              <div className="flex gap-2 flex-wrap items-center">
                <span className="text-gray-500 w-8">IND</span>
                <span className={clsx(
                  "px-1 rounded",
                  parsed.ind.rsiSig === "oversold"   ? "bg-profit/20 text-profit" :
                  parsed.ind.rsiSig === "overbought" ? "bg-loss/20 text-loss"     : "text-gray-400",
                )}>
                  RSI {parsed.ind.rsi?.toFixed(1)} ({parsed.ind.rsiSig})
                </span>
                {parsed.ind.macd && (
                  <span className={clsx(
                    "px-1 rounded",
                    parsed.ind.macd === "bullish" ? "bg-profit/20 text-profit" : "bg-loss/20 text-loss",
                  )}>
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

        {/* ── Footer ── */}
        <p className="text-[10px] text-gray-600 mt-4 text-center">
          Triggers when live price reaches {signal.entry_price?.toFixed(5)} ± {
            signal.asset_class === "forex" ? "0.05%" :
            signal.asset_class === "crypto" ? "0.10%" : "0.20%"
          } tolerance
        </p>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Pending Entry Row
// ---------------------------------------------------------------------------

function PendingRow({ pending }) {
  const minsLeft = Math.max(0, Math.round(
    (new Date(pending.expires_at) - Date.now()) / 60000
  ));
  const dirColor = pending.direction === "long" ? "text-profit" : "text-loss";
  const urgency  = minsLeft < 30 ? "border-yellow-600/60 bg-yellow-950/30" : "border-yellow-900/40 bg-dark-700/60";

  return (
    <li className={clsx("border rounded-lg px-3 py-2 text-xs", urgency)}>
      <div className="flex items-center justify-between">
        <span className="flex items-center gap-1.5">
          <Target size={11} className="text-yellow-400 shrink-0" />
          <span className="font-semibold text-white">{pending.symbol}</span>
          <span className={clsx("font-medium", dirColor)}>{pending.direction?.toUpperCase()}</span>
          {pending.strategy && (
            <span className="text-blue-400/70 font-mono text-[10px] truncate max-w-[6rem]">{pending.strategy}</span>
          )}
        </span>
        <span className={clsx(
          "flex items-center gap-1 tabular-nums",
          minsLeft < 30 ? "text-yellow-400" : "text-yellow-500/80",
        )}>
          <Clock size={9} />{minsLeft}m left
        </span>
      </div>

      <div className="mt-1.5 font-mono text-gray-400 flex gap-3 flex-wrap">
        <span>@ <span className="text-blue-300">{pending.entry_price?.toFixed(5)}</span></span>
        {pending.suggested_sl && (
          <span>SL <span className="text-red-400">{pending.suggested_sl?.toFixed(5)}</span></span>
        )}
        {pending.suggested_tp && (
          <span>TP <span className="text-green-400">{pending.suggested_tp?.toFixed(5)}</span></span>
        )}
      </div>

      <div className="mt-1 flex gap-3 text-gray-600">
        {pending.confidence != null && (
          <span>conf <span className="text-gray-400">{(pending.confidence * 100).toFixed(0)}%</span></span>
        )}
        {pending.tolerance_pct != null && (
          <span>tol <span className="text-gray-500">±{pending.tolerance_pct}%</span></span>
        )}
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

  // React to WebSocket frames
  useEffect(() => {
    if (!liveData) return;

    if (liveData.type === "signal") {
      setSignals((prev) => {
        if (prev.some((s) => s.id === liveData.id)) return prev;
        return [liveData, ...prev].slice(0, 20);
      });
    }

    if (liveData.type === "heartbeat") {
      if (liveData.pending_entries) setPending(liveData.pending_entries);
    }

    // Refresh signal list when a trade opens so "WAITING" badges update
    if (liveData.type === "trade_opened") {
      refresh();
    }
  }, [liveData, refresh]);

  const pendingSymbols = useMemo(
    () => new Set(pending.map((p) => p.symbol)),
    [pending],
  );

  return (
    <>
      {selected && (
        <SignalModal
          signal={selected}
          onClose={() => setSelected(null)}
        />
      )}

      <div className="bg-dark-800 border border-dark-600 rounded-xl p-5 flex flex-col gap-4">

        {/* ── Pending Entries ── */}
        {pending.length > 0 && (
          <div>
            <h3 className="text-xs font-semibold text-yellow-400/80 uppercase tracking-wider mb-2 flex items-center gap-1.5">
              <Target size={11} /> Waiting for Entry ({pending.length})
            </h3>
            <ul className="space-y-1.5">
              {pending.map((p, i) => <PendingRow key={p.signal_id ?? p.symbol ?? i} pending={p} />)}
            </ul>
          </div>
        )}

        {/* ── Signal Feed ── */}
        <div>
          <h2 className="text-sm font-semibold text-gray-300 uppercase tracking-wider mb-3">
            Signal Feed
          </h2>

          {signals.length === 0 ? (
            <p className="text-gray-600 text-sm text-center py-6">Scanning for setups…</p>
          ) : (
            <ul className="space-y-2 max-h-72 overflow-y-auto pr-1">
              {signals.map((s) => {
                const confirmed  = s.signal_type === "confirmed";
                const hasPending = pendingSymbols.has(s.symbol);

                return (
                  <li
                    key={s.id}
                    onClick={() => setSelected(s)}
                    className={clsx(
                      "rounded-lg p-3 text-xs cursor-pointer border transition-all",
                      hasPending
                        ? "bg-dark-700 border-yellow-900/50 hover:border-yellow-700/60"
                        : "bg-dark-700 border-transparent hover:bg-dark-600 hover:border-dark-500",
                    )}
                  >
                    <div className="flex items-center justify-between mb-1">
                      {/* Left: symbol + direction + pending badge */}
                      <span className="flex items-center gap-1.5 font-semibold text-white min-w-0">
                        {confirmed
                          ? <CheckCircle size={13} className="text-profit shrink-0" />
                          : <Zap size={13} className="text-signal shrink-0" />}
                        <span className="truncate">{s.symbol}</span>
                        <span className={clsx(
                          "px-1.5 py-0.5 rounded text-[10px] shrink-0",
                          s.direction === "long" ? "bg-profit/20 text-profit" : "bg-loss/20 text-loss",
                        )}>
                          {s.direction?.toUpperCase()}
                        </span>
                        {hasPending && (
                          <span className="text-[9px] bg-yellow-900/50 text-yellow-400 px-1 py-0.5 rounded shrink-0">
                            ⏳ WAITING
                          </span>
                        )}
                      </span>

                      {/* Right: type badge */}
                      <span className={clsx(
                        "px-1.5 py-0.5 rounded text-[10px] shrink-0",
                        confirmed ? "bg-green-900/40 text-green-300" : "bg-yellow-900/40 text-yellow-300",
                      )}>
                        {s.signal_type}
                      </span>
                    </div>

                    {/* Timestamp row */}
                    <div className="flex items-center gap-1.5 mb-1.5 text-gray-600">
                      <Clock size={9} />
                      <span
                        className="tabular-nums"
                        title={fmtDateTime(s.created_at)}
                      >
                        {fmtTime(s.created_at)}
                      </span>
                      <span className="text-gray-700">·</span>
                      <span>{timeAgo(s.created_at)}</span>
                      {s.timeframe && <><span className="text-gray-700">·</span><span>{s.timeframe}</span></>}
                    </div>

                    {/* Prices */}
                    <div className="flex gap-3 text-gray-400 font-mono flex-wrap">
                      <span>Entry <span className="text-gray-200">{s.entry_price?.toFixed(5)}</span></span>
                      <span>SL <span className="text-red-400">{s.suggested_sl?.toFixed(5)}</span></span>
                      <span>TP <span className="text-green-400">{s.suggested_tp?.toFixed(5)}</span></span>
                    </div>

                    {/* Scores + strategy */}
                    <div className="mt-1 flex gap-3 text-gray-500 flex-wrap">
                      <span className="tabular-nums">SMC:{s.smc_score?.toFixed(2)}</span>
                      <span className="tabular-nums">ICT:{s.ict_score?.toFixed(2)}</span>
                      <span className="tabular-nums">IND:{s.indicator_score?.toFixed(2)}</span>
                      <span className="ml-auto text-blue-400/70 truncate max-w-[9rem]">{s.strategy}</span>
                    </div>

                    <p className="mt-1.5 text-gray-600 text-[10px]">Tap for live setup ↗</p>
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
