# Account Setup & API Key Generation Guide

This guide walks you through creating trading accounts and generating the API keys
needed by Alpha Bot for each supported asset class.

---

## 1. Forex – OANDA

### 1.1 Create an Account
1. Navigate to **https://www.oanda.com** and click **"Open a Demo Account"**
   (free, no deposit required). For live trading click **"Open a Live Account"**.
2. Complete the registration form (email, name, country, phone).
3. Verify your email and log in to the **OANDA fxTrade** platform.

### 1.2 Generate an API Token
1. Once logged in, click the top-right **account menu → Manage API Access**.
2. Click **"Generate"** next to *Personal Access Token*.
3. Copy the token – you will **not** be able to view it again.
4. Find your **Account ID** in the top-right dropdown (e.g. `101-002-12345678-001`).

### 1.3 Set in `.env`
```env
OANDA_ACCOUNT_ID=101-002-12345678-001
OANDA_API_KEY=<your-personal-access-token>
OANDA_ENV=practice          # change to "live" for real money
```

> **Supported pairs (configured via `FOREX_PAIRS`):**
> `EUR_USD`, `GBP_USD`, `USD_JPY`, `AUD_USD`, `XAU_USD` (Gold), and more.

---

## 2. Crypto – Binance

### 2.1 Create an Account
1. Go to **https://www.binance.com** (or **https://testnet.binance.vision** for testnet).
2. Register with your email and complete **KYC** (Identity Verification) for full API access.

### 2.2 Enable Futures Trading
1. In your account, go to **Derivatives → USDⓈ-M Futures → Open Account**.
2. Accept the Futures User Agreement.

### 2.3 Generate API Keys
1. Go to **Account → API Management**.
2. Click **"Create API"**, choose **"System Generated"**.
3. Label it (e.g. `alpha-bot`), complete the security verification.
4. On the next screen, configure:
   - ✅ **Enable Reading**
   - ✅ **Enable Futures**
   - ✅ **Enable Spot & Margin Trading** (if using spot)
   - ❌ **Withdraw** – do NOT enable withdrawal permissions
5. Set an **IP Whitelist** to your server's IP address for maximum security.
6. Copy the **API Key** and **Secret Key** – the secret is shown only once.

### 2.4 Testnet Setup (Recommended First)
1. Go to **https://testnet.binance.vision** and log in with GitHub.
2. Click **"Generate HMAC_SHA256 Key"** under API Keys.
3. Set `BINANCE_TESTNET=true` to route all requests to the testnet.

### 2.5 Set in `.env`
```env
BINANCE_API_KEY=<your-api-key>
BINANCE_SECRET=<your-secret-key>
BINANCE_TESTNET=true          # change to false for mainnet
```

---

## 3. Equities – Alpaca

### 3.1 Create an Account
1. Go to **https://alpaca.markets** and click **"Sign Up"**.
2. Complete email verification.
3. For paper trading (free) you do NOT need to fund the account.
4. For live trading, complete the brokerage account application.

### 3.2 Generate API Keys
1. Log in to the **Alpaca dashboard** at https://app.alpaca.markets.
2. Click **"View"** under *Your API Keys* in the right sidebar.
3. Click **"Generate New Key"**.
4. Copy the **Key ID** and **Secret Key** – shown only once.

### 3.3 Paper vs Live
- Paper endpoint: `https://paper-api.alpaca.markets`
- Live endpoint: `https://api.alpaca.markets`
- Alpha Bot uses paper mode by default (`ALPACA_PAPER=true`).

### 3.4 Set in `.env`
```env
ALPACA_API_KEY=<your-key-id>
ALPACA_SECRET=<your-secret-key>
ALPACA_PAPER=true             # change to false for live
```

---

## 4. Telegram Bot

### 4.1 Create the Bot
1. Open Telegram and search for **@BotFather**.
2. Send `/newbot` and follow the prompts (name → username).
3. BotFather will reply with your **Bot Token**: `123456:ABCdef...`

### 4.2 Get Your Chat ID
1. Start a conversation with your new bot (send `/start`).
2. Open in a browser: `https://api.telegram.org/bot<TOKEN>/getUpdates`
3. Find `"chat":{"id":` in the response – that number is your **Chat ID**.

### 4.3 Set in `.env`
```env
TELEGRAM_BOT_TOKEN=123456:ABCdef...
TELEGRAM_CHAT_ID=987654321
```

### 4.4 Available Commands
| Command    | Action                              |
|------------|-------------------------------------|
| `/status`  | Show balance, open trades, daily PnL |
| `/trades`  | List open trades with close buttons  |
| `/pause`   | Pause new trade execution            |
| `/resume`  | Resume trade execution               |

---

## Security Checklist

- [ ] `.env` file is in `.gitignore` – **never commit it**
- [ ] API keys have the **minimum required permissions** (no withdrawal)
- [ ] IP whitelist enabled on exchange API keys
- [ ] Start with paper / testnet until you are confident in the strategy
- [ ] Set `DRY_RUN=true` for initial testing (no orders placed)
- [ ] Keep `RISK_PER_TRADE_PCT ≤ 1%` when going live
