# Alpha Bot – Automated Multi-Asset Trading System

A production-grade, automated trading bot powered by **Smart Money Concepts (SMC)**
and **ICT (Inner Circle Trader)** methodologies, with standard technical analysis
as secondary confirmation. Trades Forex, Crypto, and Equities via a unified engine.

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                    React Dashboard                   │
│     Live PnL · Active Trades · Signal Feed · Stats  │
└────────────────────┬────────────────────────────────┘
                     │ HTTP REST / WebSocket
┌────────────────────▼────────────────────────────────┐
│               FastAPI Backend (Python)               │
│                                                     │
│  ┌──────────────────────────────────────────────┐  │
│  │              Trading Engine                  │  │
│  │                                              │  │
│  │  ┌──────────┐  ┌──────────┐  ┌───────────┐ │  │
│  │  │  SMC     │  │   ICT    │  │Indicators │ │  │
│  │  │ ·Ord Blk │  │·Power of3│  │  · RSI    │ │  │
│  │  │ ·Brkr Blk│  │·Killzones│  │  · MACD   │ │  │
│  │  │ · FVG    │  │·Liq Sweep│  │  · Vol Prof│ │  │
│  │  └────┬─────┘  └────┬─────┘  └─────┬─────┘ │  │
│  │       └─────────────▼──────────────┘        │  │
│  │                Signal Engine                 │  │
│  │           (SMC×40 + ICT×35 + IND×25)        │  │
│  │                     │                        │  │
│  │              Risk Manager                    │  │
│  │        (Position Sizing · SL/TP)             │  │
│  └──────────────────┬───────────────────────────┘  │
│                     │                               │
│  ┌──────────────────▼────────────────────────────┐ │
│  │              Broker Layer                     │ │
│  │  OANDA (Forex) │ Binance (Crypto) │ Alpaca   │ │
│  └───────────────────────────────────────────────┘ │
│                                                     │
│  Telegram Bot: Alerts + Manual Override Buttons     │
└─────────────────────────────────────────────────────┘
```

---

## Strategy Overview

### Smart Money Concepts (SMC)
| Component       | What it detects                                     |
|-----------------|-----------------------------------------------------|
| Order Blocks    | Last opposing candle before an impulse move         |
| Breaker Blocks  | Invalidated OBs that price returns to (role flip)   |
| Fair Value Gaps | Price imbalances between candle[n-1] and candle[n+1]|
| BOS / CHoCH     | Break of Structure / Change of Character            |

### ICT Methodology
| Component          | What it detects                                 |
|--------------------|-------------------------------------------------|
| Killzones          | London Open, NY Open, Asian session windows     |
| Power of 3 (PO3)   | Accumulation → Manipulation → Distribution     |
| Liquidity Sweeps   | Equal high/low sweeps with rejection wicks      |
| OTE Zone           | Optimal Trade Entry (61.8–78.6% Fibonacci)      |
| Displacement       | Large-body candle = smart money entry           |

### Confirmation Indicators
| Indicator      | Usage                                           |
|----------------|-------------------------------------------------|
| RSI (14)       | Oversold/overbought + divergence detection      |
| MACD (12/26/9) | Momentum crossover confirmation                 |
| Volume Profile | POC / VAH / VAL support-resistance levels       |
| ATR (14)       | Dynamic stop-loss sizing                        |
| EMA 20/50/200  | Trend direction filter                          |

---

## Quick Start

### 1. Clone & Configure

```bash
git clone https://github.com/latagedisonl-ops/trading-bot.git
cd trading-bot
cp .env.example .env
# Edit .env with your API keys – see docs/ACCOUNT_SETUP.md
```

### 2. Run with Docker (recommended)

```bash
mkdir -p data
docker compose up -d --build

# Dashboard → http://localhost:3000
# API docs  → http://localhost:8000/docs
```

### 3. Run Locally (dev mode)

```bash
# Backend
cd trading-bot
python -m venv venv && source venv/bin/activate
pip install -r backend/requirements.txt
DEV=true uvicorn backend.main:app --reload

# Frontend (separate terminal)
cd frontend
npm install
npm start
```

### 4. Run Tests

```bash
pip install pytest pytest-asyncio
pytest backend/tests/ -v
```

---

## Configuration Reference

All settings live in `.env`. Key parameters:

| Variable              | Default  | Description                          |
|-----------------------|----------|--------------------------------------|
| `DRY_RUN`             | `true`   | No real orders – simulation only     |
| `RISK_PER_TRADE_PCT`  | `1.0`    | % of balance to risk per trade       |
| `MAX_OPEN_TRADES`     | `5`      | Concurrent position limit            |
| `DEFAULT_RR_RATIO`    | `2.0`    | Minimum reward:risk ratio            |
| `MAX_DAILY_DD_PCT`    | `5.0`    | Kill-switch daily drawdown threshold |
| `USE_STRUCTURE_SL`    | `true`   | SL placed at structure vs fixed ATR  |
| `PRIMARY_TF`          | `H1`     | Analysis timeframe                   |

Full list: see `.env.example`

---

## API Reference

Interactive docs at `http://localhost:8000/docs`

| Method | Endpoint                     | Description              |
|--------|------------------------------|--------------------------|
| GET    | `/api/status`                | Engine status & balance  |
| GET    | `/api/trades`                | Trade history            |
| GET    | `/api/trades/{id}`           | Single trade             |
| POST   | `/api/trades/{id}/close`     | Manual close             |
| GET    | `/api/signals`               | Recent signals (24h)     |
| GET    | `/api/performance`           | Daily PnL history        |
| WS     | `/ws/live`                   | Real-time updates        |

---

## Documentation

- **Account Setup & API Keys** → [`docs/ACCOUNT_SETUP.md`](docs/ACCOUNT_SETUP.md)
- **Deployment Guide** → [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)

---

## Disclaimer

This software is provided for **educational and research purposes only**.
Trading financial instruments involves substantial risk of loss.
Past performance of any strategy does not guarantee future results.
Always test thoroughly in a paper/demo account before risking real capital.
The authors accept no liability for financial losses incurred through use of this software.
