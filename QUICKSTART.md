# Alpha Bot – Quick-Start Tutorial

A plain-English, step-by-step guide to go from zero to a running bot.

---

## What You Need Before Starting

Download and install each dependency before running any commands.

### Core Tools

| Dependency | Version | Download Link | Install Check |
|---|---|---|---|
| **Python** | 3.10+ | [python.org/downloads](https://www.python.org/downloads/) | `python3 --version` |
| **pip** | latest | Bundled with Python | `pip --version` |
| **Node.js** | 18+ | [nodejs.org/en/download](https://nodejs.org/en/download/) | `node --version` |
| **npm** | 9+ | Bundled with Node.js | `npm --version` |
| **Git** | any | [git-scm.com/downloads](https://git-scm.com/downloads) | `git --version` |
| **Docker Desktop** | latest | [docker.com/products/docker-desktop](https://www.docker.com/products/docker-desktop/) | `docker --version` |

> **Docker Desktop** bundles both Docker Engine and Docker Compose.
> If you use the Docker shortcut in Step 7, Python and Node.js are **not** required on your machine.

---

### Exchange / Broker Accounts

Sign up for at least **one** broker (you do not need all three):

| Broker | Asset Class | Sign-up Link | Free Tier |
|---|---|---|---|
| **OANDA** | Forex | [oanda.com/register](https://www.oanda.com/register/) | Free demo account, no deposit |
| **Binance** | Crypto | [binance.com/register](https://www.binance.com/en/register) | Testnet available at [testnet.binance.vision](https://testnet.binance.vision) |
| **Alpaca** | US Equities | [app.alpaca.markets/signup](https://app.alpaca.markets/signup) | Free paper-trading account |

---

### Python Packages (auto-installed in Step 3)

These are installed automatically from `backend/requirements.txt` — no manual action needed:

| Package | Purpose | PyPI Link |
|---|---|---|
| `fastapi` | REST API + WebSocket server | [pypi.org/project/fastapi](https://pypi.org/project/fastapi/) |
| `uvicorn` | ASGI web server | [pypi.org/project/uvicorn](https://pypi.org/project/uvicorn/) |
| `pandas` | OHLCV data manipulation | [pypi.org/project/pandas](https://pypi.org/project/pandas/) |
| `numpy` | Numerical calculations | [pypi.org/project/numpy](https://pypi.org/project/numpy/) |
| `sqlalchemy` | Database ORM | [pypi.org/project/sqlalchemy](https://pypi.org/project/sqlalchemy/) |
| `httpx` | Async HTTP client (broker APIs) | [pypi.org/project/httpx](https://pypi.org/project/httpx/) |
| `python-telegram-bot` | Telegram alerts + commands | [pypi.org/project/python-telegram-bot](https://pypi.org/project/python-telegram-bot/) |
| `ccxt` | Binance / crypto exchange connector | [pypi.org/project/ccxt](https://pypi.org/project/ccxt/) |
| `python-dotenv` | Loads `.env` config file | [pypi.org/project/python-dotenv](https://pypi.org/project/python-dotenv/) |
| `apscheduler` | Daily summary scheduler | [pypi.org/project/apscheduler](https://pypi.org/project/APScheduler/) |
| `pytest` | Test runner | [pypi.org/project/pytest](https://pypi.org/project/pytest/) |

---

### Node / React Packages (auto-installed in Step 6)

Installed automatically via `npm install` — no manual action needed:

| Package | Purpose | npm Link |
|---|---|---|
| `react` + `react-dom` | UI framework | [npmjs.com/package/react](https://www.npmjs.com/package/react) |
| `recharts` | PnL + performance charts | [npmjs.com/package/recharts](https://www.npmjs.com/package/recharts) |
| `lucide-react` | Icons | [npmjs.com/package/lucide-react](https://www.npmjs.com/package/lucide-react) |
| `tailwindcss` | Utility CSS (dark theme) | [npmjs.com/package/tailwindcss](https://www.npmjs.com/package/tailwindcss) |
| `clsx` | Conditional class names | [npmjs.com/package/clsx](https://www.npmjs.com/package/clsx) |

---

## Step 1 – Get the Code

```bash
git clone https://github.com/latagedisonl-ops/Trading-bot.git
cd Trading-bot
```

---

## Step 2 – Configure Your Environment

```bash
cp .env.example .env
```

Open `.env` in any text editor. The only fields you **must** fill in to trade are:

```env
# Keep this TRUE until you are comfortable with the bot
DRY_RUN=true

# Paste your broker credentials (see docs/ACCOUNT_SETUP.md for how to get them)
OANDA_ACCOUNT_ID=101-002-xxxxxxxx-001
OANDA_API_KEY=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
OANDA_ENV=practice

BINANCE_API_KEY=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
BINANCE_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
BINANCE_TESTNET=true

# Telegram (optional but recommended)
TELEGRAM_BOT_TOKEN=123456:ABCdef...
TELEGRAM_CHAT_ID=987654321
```

> Leave everything else at its default value for now.

---

## Step 3 – Install Python Dependencies

```bash
cd Trading-bot                         # project root
python3 -m venv venv                   # create isolated environment
source venv/bin/activate               # Linux/Mac
# venv\Scripts\activate               # Windows

pip install -r backend/requirements.txt
```

---

## Step 4 – Verify the Installation (Run Tests)

```bash
pytest backend/tests/ -v
```

All tests should pass. This confirms the SMC, ICT, Indicator, and Risk modules
are working correctly with no external API calls needed.

---

## Step 5 – Start the Backend

```bash
mkdir -p data           # persistent database folder

python -m backend.main
# OR
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

You should see:
```
INFO | Alpha Bot v1.0.0  –  DRY_RUN=True
INFO | Uvicorn running on http://0.0.0.0:8000
```

Open **http://localhost:8000/docs** – the interactive API explorer confirms the server is up.

---

## Step 6 – Start the Dashboard

Open a **second terminal**:

```bash
cd Trading-bot/frontend
npm install
npm start
```

Open **http://localhost:3000** – you will see the dark-theme dashboard with
live connection indicator, PnL chart, signal feed, and trade table.

---

## Step 7 – (Optional) Run Everything with Docker

If you have Docker installed, this replaces Steps 3-6 with a single command:

```bash
cd Trading-bot
mkdir -p data
docker compose up -d --build
```

| Service   | URL                          |
|-----------|------------------------------|
| Dashboard | http://localhost:3000        |
| API docs  | http://localhost:8000/docs   |
| API health| http://localhost:8000/api/health |

Check logs anytime:
```bash
docker compose logs -f backend
```

---

## Step 8 – Connect Telegram (Optional)

1. Message **@BotFather** on Telegram → `/newbot` → copy the token
2. Message your new bot → `/start`
3. Visit `https://api.telegram.org/bot<TOKEN>/getUpdates` → copy your `chat.id`
4. Paste both into `.env` and restart the bot

Commands available in Telegram:

| Command | What it does |
|---|---|
| `/status` | Balance, open trades, daily PnL |
| `/trades` | Lists open trades with a Close button |
| `/pause` | Stops the bot from opening new trades |
| `/resume` | Re-enables trading |

---

## Step 9 – Go Live (When Ready)

Edit `.env`:

```env
DRY_RUN=false          # ← real orders will be placed
OANDA_ENV=live         # ← switch from demo to live account
BINANCE_TESTNET=false
ALPACA_PAPER=false
```

**Recommended checklist before going live:**
- [ ] Ran in `DRY_RUN=true` for at least 1 week
- [ ] Reviewed signals in Telegram – do they match your expectations?
- [ ] `RISK_PER_TRADE_PCT` is ≤ 1.0 (never start above 1%)
- [ ] `MAX_OPEN_TRADES` is ≤ 5
- [ ] `MAX_DAILY_DD_PCT` is set (5% is a safe default kill-switch)
- [ ] API keys have NO withdrawal permission on the exchange

---

## How the Bot Decides to Trade

```
Every 60 seconds, for each symbol:

  1. Download last 200 candles (H1 by default)
         ↓
  2. SMC analysis  ──→ Order Block? FVG? BOS?       score × 40%
     ICT analysis  ──→ Killzone? Sweep? OTE zone?   score × 35%
     Indicators    ──→ RSI / MACD / Volume Profile   score × 25%
         ↓
  3. Composite confidence score (0 – 1)
     < 0.35  →  ignore
     0.35–0.55 → "Potential Signal" Telegram alert
     ≥ 0.55  →  place trade
         ↓
  4. Risk Manager calculates:
     position size  =  (balance × risk%) / |entry − SL|
     SL             =  structure level + 1 ATR buffer
     TP             =  entry + (SL distance × R:R ratio)
         ↓
  5. Order sent to broker → Telegram "Trade Executed" alert
```

---

## Key Files Reference

```
Trading-bot/
├── .env                        ← your credentials (never commit this)
├── backend/
│   ├── core/config.py          ← all settings
│   ├── core/engine.py          ← main trading loop
│   ├── core/broker.py          ← exchange connectors
│   ├── strategies/
│   │   ├── smc.py              ← Order Blocks, FVG, BOS
│   │   ├── ict.py              ← Killzones, Sweeps, OTE
│   │   ├── indicators.py       ← RSI, MACD, Volume Profile
│   │   └── signal_engine.py    ← combines all 3 → trade decision
│   ├── risk/manager.py         ← position size + SL/TP
│   └── data/feed.py            ← market data (OANDA/Binance/Alpaca)
├── frontend/src/               ← React dashboard
├── docs/
│   ├── ACCOUNT_SETUP.md        ← how to get API keys
│   └── DEPLOYMENT.md           ← VPS / Heroku / SSL guide
└── docker-compose.yml          ← one-command deployment
```

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `ModuleNotFoundError` | Did you activate the venv? `source venv/bin/activate` |
| Dashboard shows "Disconnected" | Is the backend running on port 8000? |
| No signals appearing | Normal in quiet markets – check logs for errors |
| `OANDA 401 Unauthorized` | Wrong API key or using live key on practice env |
| `Binance 400 Bad Request` | Pair format must be `BTC/USDT` not `BTCUSDT` |
| Tests fail | Run `pip install -r backend/requirements.txt` again |
