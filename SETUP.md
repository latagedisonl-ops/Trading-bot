# Alpha Bot – Setup Tutorial

A simple step-by-step guide to get the trading bot running locally in dry-run (paper) mode.

---

## Prerequisites

- [Docker Desktop](https://docs.docker.com/get-docker/) (includes Docker Compose)
- Git
- A terminal / command prompt

---

## Step 1 – Clone the repository

```bash
git clone https://github.com/latagedisonl-ops/Trading-bot.git
cd Trading-bot
```

---

## Step 2 – Create your environment file

```bash
cp .env.example .env
```

Open `.env` in any text editor. The defaults are safe for a first run:

| Setting | Default | What it does |
|---|---|---|
| `DRY_RUN` | `true` | Paper-trades only – no real money |
| `ENABLE_FOREX` | `true` | Runs forex strategy |
| `ENABLE_CRYPTO` | `true` | Runs crypto strategy |
| `ENABLE_EQUITIES` | `false` | Equities off by default |
| `RISK_PER_TRADE_PCT` | `1.0` | 1% of balance risked per trade |
| `MAX_DAILY_DD_PCT` | `5.0` | Auto-stops if daily loss exceeds 5% |

Leave everything else blank for now – the bot uses a synthetic data feed when no broker keys are provided.

---

## Step 3 – (Optional) Add broker API keys

Only needed if you want live data or real/paper trading:

**OANDA (Forex)**
1. Sign up at [oanda.com](https://www.oanda.com) → create a *Practice* account
2. Go to **My Account → Manage API Access** → generate a key
3. Paste into `.env`:
   ```
   OANDA_ACCOUNT_ID=your-account-id
   OANDA_API_KEY=your-api-key
   OANDA_ENV=practice
   ```

**Binance (Crypto)**
1. Sign up at [testnet.binance.vision](https://testnet.binance.vision) for the testnet
2. Generate an API key pair
3. Paste into `.env`:
   ```
   BINANCE_API_KEY=your-key
   BINANCE_SECRET=your-secret
   BINANCE_TESTNET=true
   ```

**Alpaca (Equities)**
1. Sign up at [alpaca.markets](https://alpaca.markets) → use the *Paper* account
2. Dashboard → **API Keys** → generate
3. Paste into `.env`:
   ```
   ALPACA_API_KEY=your-key
   ALPACA_SECRET=your-secret
   ALPACA_PAPER=true
   ```

---

## Step 4 – (Optional) Set up Telegram alerts

1. Message [@BotFather](https://t.me/BotFather) on Telegram → `/newbot` → follow prompts
2. Copy the token it gives you
3. Start a chat with your new bot, then visit:
   `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` to find your `chat_id`
4. Paste into `.env`:
   ```
   TELEGRAM_BOT_TOKEN=your-token
   TELEGRAM_CHAT_ID=your-chat-id
   ```

---

## Step 5 – Create the data directory and start the bot

```bash
mkdir -p data
docker compose up -d --build
```

The first build takes ~2-3 minutes. Once done, both services start automatically.

---

## Step 6 – Verify everything is running

| URL | What you should see |
|---|---|
| `http://localhost:3000` | React dashboard |
| `http://localhost:8000/docs` | FastAPI interactive API docs |
| `http://localhost:8000/api/health` | `{"status": "ok"}` |
| `http://localhost:8000/api/status` | Engine state (running/paused, open trades) |

Check container logs if anything looks wrong:

```bash
docker compose logs -f backend
docker compose logs -f frontend
```

---

## Step 7 – Run the test suite

```bash
docker compose exec backend pytest backend/tests/ -v
```

All 20+ tests should pass.

---

## Step 8 – Go live (when ready)

1. Set `DRY_RUN=false` in `.env`
2. Set broker environments to `live` / `false` (e.g. `OANDA_ENV=live`, `BINANCE_TESTNET=false`)
3. Restart: `docker compose up -d`

> **Warning:** Live trading uses real money. Start with small position sizes and monitor closely.

---

## Stopping the bot

```bash
docker compose down
```

Data (trades, logs, SQLite DB) is preserved in the `./data/` folder.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Port 3000 or 8000 already in use | Change `ports` in `docker-compose.yml` (e.g. `3001:80`) |
| Build fails on Apple Silicon (M1/M2) | Add `platform: linux/amd64` under each service in `docker-compose.yml` |
| Dashboard shows "Disconnected" | Backend is still starting – wait 15s and refresh |
| No signals generated | Normal in dry-run with synthetic data – signals appear when market conditions align |

---

## Further reading

- [`docs/ACCOUNT_SETUP.md`](docs/ACCOUNT_SETUP.md) – detailed broker account creation walkthrough
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) – VPS / systemd / SSL deployment guide
- [`README.md`](README.md) – full architecture overview
