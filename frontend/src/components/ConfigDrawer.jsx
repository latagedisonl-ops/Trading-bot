import React, { useEffect, useState } from "react";
import clsx from "clsx";
import { X, Save, RefreshCw, ChevronDown, ChevronUp } from "lucide-react";
import { api } from "../utils/api";

function Field({ label, type = "text", value, onChange, step, min, max, hint }) {
  return (
    <div>
      <label className="block text-[11px] text-gray-400 uppercase tracking-wider mb-1">
        {label}
      </label>
      <input
        type={type}
        value={value ?? ""}
        onChange={(e) =>
          onChange(type === "number" ? parseFloat(e.target.value) : e.target.value)
        }
        step={step}
        min={min}
        max={max}
        className="w-full bg-dark-700 border border-dark-600 rounded-lg px-3 py-2 text-sm text-white font-mono focus:outline-none focus:border-blue-500 transition-colors"
      />
      {hint && <p className="text-[11px] text-gray-600 mt-1">{hint}</p>}
    </div>
  );
}

function Toggle({ label, description, checked, onChange }) {
  return (
    <div className="flex items-center justify-between py-2.5">
      <div>
        <p className="text-sm text-gray-200">{label}</p>
        {description && <p className="text-[11px] text-gray-500 mt-0.5">{description}</p>}
      </div>
      <button
        type="button"
        onClick={() => onChange(!checked)}
        className={clsx(
          "relative inline-flex h-5 w-9 flex-shrink-0 items-center rounded-full transition-colors",
          checked ? "bg-blue-600" : "bg-dark-600"
        )}
      >
        <span
          className={clsx(
            "inline-block h-3.5 w-3.5 transform rounded-full bg-white transition-transform",
            checked ? "translate-x-5" : "translate-x-0.5"
          )}
        />
      </button>
    </div>
  );
}

function Section({ title, children, defaultOpen = true }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="border border-dark-600 rounded-lg overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="w-full flex items-center justify-between px-4 py-3 bg-dark-700 text-left"
      >
        <span className="text-xs font-semibold text-gray-300 uppercase tracking-wider">{title}</span>
        {open ? <ChevronUp size={14} className="text-gray-500" /> : <ChevronDown size={14} className="text-gray-500" />}
      </button>
      {open && <div className="px-4 py-4 space-y-4 bg-dark-800">{children}</div>}
    </div>
  );
}

export default function ConfigDrawer({ open, onClose, onSaved }) {
  const [cfg, setCfg]       = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (open) api.getConfig().then(setCfg).catch(() => {});
  }, [open]);

  const set = (path, value) => {
    setCfg((prev) => {
      const next  = { ...prev };
      const parts = path.split(".");
      let obj = next;
      for (let i = 0; i < parts.length - 1; i++) {
        obj[parts[i]] = { ...obj[parts[i]] };
        obj = obj[parts[i]];
      }
      obj[parts[parts.length - 1]] = value;
      return next;
    });
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      await api.updateConfig({ risk: cfg.risk, strategy: cfg.strategy });
      onSaved?.();
      onClose();
    } catch (e) {
      alert("Save failed: " + e.message);
    } finally {
      setSaving(false);
    }
  };

  if (!open) return null;

  return (
    <>
      {/* Backdrop */}
      <div className="fixed inset-0 bg-black/60 z-40" onClick={onClose} />

      {/* Slide-over panel */}
      <div className="fixed right-0 top-0 h-full w-full max-w-md bg-dark-800 border-l border-dark-600 z-50 flex flex-col shadow-2xl">

        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-dark-600">
          <div>
            <h2 className="text-base font-semibold text-white">Bot Configuration</h2>
            <p className="text-[11px] text-gray-500 mt-0.5">Changes apply on next engine restart</p>
          </div>
          <button onClick={onClose} className="text-gray-400 hover:text-white transition-colors p-1">
            <X size={18} />
          </button>
        </div>

        {/* Scrollable content */}
        <div className="flex-1 overflow-y-auto px-5 py-5 space-y-4">
          {!cfg ? (
            <div className="flex items-center justify-center h-40 text-gray-500">
              <RefreshCw size={18} className="animate-spin mr-2" />
              Loading config…
            </div>
          ) : (
            <>
              {/* Risk */}
              <Section title="Risk Management">
                <Field
                  label="Risk Per Trade (%)"
                  type="number"
                  value={cfg.risk?.risk_per_trade_pct}
                  onChange={(v) => set("risk.risk_per_trade_pct", v)}
                  step={0.1} min={0.1} max={10}
                  hint="% of account balance risked per trade"
                />
                <Field
                  label="Max Open Trades"
                  type="number"
                  value={cfg.risk?.max_open_trades}
                  onChange={(v) => set("risk.max_open_trades", v)}
                  step={1} min={1} max={20}
                />
                <Field
                  label="Default R:R Ratio"
                  type="number"
                  value={cfg.risk?.default_rr_ratio}
                  onChange={(v) => set("risk.default_rr_ratio", v)}
                  step={0.5} min={0.5} max={10}
                  hint="Minimum reward-to-risk for trade entry"
                />
                <Field
                  label="Max Daily Drawdown (%)"
                  type="number"
                  value={cfg.risk?.max_daily_drawdown_pct}
                  onChange={(v) => set("risk.max_daily_drawdown_pct", v)}
                  step={0.5} min={1} max={25}
                  hint="Engine halts new trades if daily loss exceeds this"
                />
              </Section>

              {/* Asset classes */}
              <Section title="Asset Classes">
                <div className="divide-y divide-dark-600">
                  <Toggle
                    label="Forex"
                    description="EUR/USD, GBP/USD, USD/JPY, XAU/USD"
                    checked={cfg.strategy?.enable_forex ?? true}
                    onChange={(v) => set("strategy.enable_forex", v)}
                  />
                  <Toggle
                    label="Crypto"
                    description="BTC/USDT, ETH/USDT, SOL/USDT"
                    checked={cfg.strategy?.enable_crypto ?? true}
                    onChange={(v) => set("strategy.enable_crypto", v)}
                  />
                  <Toggle
                    label="Equities"
                    description="AAPL, TSLA, SPY (requires Alpaca)"
                    checked={cfg.strategy?.enable_equities ?? false}
                    onChange={(v) => set("strategy.enable_equities", v)}
                  />
                </div>
              </Section>

              {/* Symbol lists */}
              <Section title="Symbol Lists" defaultOpen={false}>
                <Field
                  label="Forex Pairs (comma-separated)"
                  value={cfg.strategy?.forex_pairs?.join(", ") ?? ""}
                  onChange={(v) =>
                    set("strategy.forex_pairs", v.split(",").map((s) => s.trim()).filter(Boolean))
                  }
                  hint="e.g. EUR_USD, GBP_USD, XAU_USD"
                />
                <Field
                  label="Crypto Pairs (comma-separated)"
                  value={cfg.strategy?.crypto_pairs?.join(", ") ?? ""}
                  onChange={(v) =>
                    set("strategy.crypto_pairs", v.split(",").map((s) => s.trim()).filter(Boolean))
                  }
                  hint="e.g. BTC/USDT, ETH/USDT"
                />
              </Section>

              {/* Strategy */}
              <Section title="Strategy Settings" defaultOpen={false}>
                <div>
                  <label className="block text-[11px] text-gray-400 uppercase tracking-wider mb-1">
                    Primary Timeframe
                  </label>
                  <select
                    value={cfg.strategy?.primary_tf ?? "H1"}
                    onChange={(e) => set("strategy.primary_tf", e.target.value)}
                    className="w-full bg-dark-700 border border-dark-600 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-blue-500 transition-colors"
                  >
                    {["M5", "M15", "M30", "H1", "H4", "D1"].map((tf) => (
                      <option key={tf} value={tf}>{tf}</option>
                    ))}
                  </select>
                </div>
                <Field
                  label="FVG Min Gap (%)"
                  type="number"
                  value={cfg.strategy?.fvg_min_gap_pct}
                  onChange={(v) => set("strategy.fvg_min_gap_pct", v)}
                  step={0.01} min={0.01} max={2}
                  hint="Minimum fair-value gap size to qualify as a valid FVG"
                />
              </Section>
            </>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-4 border-t border-dark-600 flex gap-3">
          <button
            onClick={onClose}
            className="flex-1 px-4 py-2.5 bg-dark-700 hover:bg-dark-600 text-gray-300 rounded-lg text-sm font-medium transition-colors border border-dark-600"
          >
            Cancel
          </button>
          <button
            onClick={handleSave}
            disabled={saving || !cfg}
            className="flex-1 flex items-center justify-center gap-2 px-4 py-2.5 bg-blue-600 hover:bg-blue-700 text-white rounded-lg text-sm font-semibold transition-colors disabled:opacity-50"
          >
            <Save size={14} />
            {saving ? "Saving…" : "Save Changes"}
          </button>
        </div>
      </div>
    </>
  );
}
