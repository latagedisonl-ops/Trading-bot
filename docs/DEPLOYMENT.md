# Deployment Guide – Running Alpha Bot 24/7

## Option A – Docker Compose (Recommended)

Docker Compose runs the backend API + React frontend in isolated containers
on any Linux VPS (Ubuntu 22.04 recommended).

### Prerequisites
- VPS with at least **1 vCPU / 1 GB RAM** (DigitalOcean, Hetzner, AWS EC2 t3.micro)
- Ubuntu 22.04 LTS
- Ports **3000** (frontend) and **8000** (API) open in your firewall

### Step 1 – Install Docker

```bash
# Update packages
sudo apt-get update && sudo apt-get upgrade -y

# Install Docker
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
newgrp docker

# Install Docker Compose v2
sudo apt-get install -y docker-compose-plugin
docker compose version   # should print v2.x
```

### Step 2 – Clone the Repository

```bash
git clone https://github.com/latagedisonl-ops/trading-bot.git
cd trading-bot
```

### Step 3 – Configure Environment

```bash
cp .env.example .env
nano .env          # fill in your API keys
```

Key settings for production:
```env
DRY_RUN=false               # enable live trading
LOG_LEVEL=INFO
RISK_PER_TRADE_PCT=1.0      # never exceed 2% without experience
OANDA_ENV=live
BINANCE_TESTNET=false
ALPACA_PAPER=false
```

### Step 4 – Build & Start

```bash
# Create the persistent data directory
mkdir -p data

# Build and start in detached mode
docker compose up -d --build

# Verify containers are running
docker compose ps
```

Expected output:
```
NAME                    STATUS          PORTS
alpha_bot_backend       Up (healthy)    0.0.0.0:8000->8000/tcp
alpha_bot_frontend      Up              0.0.0.0:3000->80/tcp
```

### Step 5 – Verify

```bash
# Check backend health
curl http://localhost:8000/api/health

# View logs
docker compose logs -f backend

# Access dashboard
# Open http://<your-server-ip>:3000 in your browser
```

### Step 6 – Auto-restart on Reboot

Docker Compose with `restart: unless-stopped` handles this automatically.
To verify:
```bash
sudo systemctl enable docker
sudo reboot
# after reboot:
docker compose ps   # containers should be running
```

### Updating the Bot

```bash
git pull
docker compose up -d --build
```

### Monitoring Logs

```bash
# Stream all logs
docker compose logs -f

# Backend only
docker compose logs -f backend

# Last 100 lines
docker compose logs --tail=100 backend
```

---

## Option B – Manual (No Docker)

### Backend

```bash
cd trading-bot
python -m venv venv
source venv/bin/activate
pip install -r backend/requirements.txt

cp .env.example .env   # edit .env

# Run with a process manager (systemd or PM2)
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

**Systemd service** (`/etc/systemd/system/alpha-bot.service`):
```ini
[Unit]
Description=Alpha Bot Trading Engine
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/trading-bot
EnvironmentFile=/home/ubuntu/trading-bot/.env
ExecStart=/home/ubuntu/trading-bot/venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable alpha-bot
sudo systemctl start alpha-bot
sudo journalctl -u alpha-bot -f   # follow logs
```

### Frontend

```bash
cd frontend
npm install
REACT_APP_API_URL=http://<your-server-ip>:8000 npm run build

# Serve with nginx or serve
npm install -g serve
serve -s build -l 3000
```

---

## Option C – Heroku (Hobby Tier)

> Note: Free dynos sleep after 30 min of inactivity. Use Eco ($5/mo) or Standard dyno.

### Step 1 – Install Heroku CLI

```bash
curl https://cli-assets.heroku.com/install.sh | sh
heroku login
```

### Step 2 – Create App

```bash
cd trading-bot
heroku create alpha-bot-yourname
```

### Step 3 – Set Config Vars

```bash
heroku config:set DRY_RUN=false
heroku config:set OANDA_API_KEY=<your-key>
heroku config:set OANDA_ACCOUNT_ID=<your-id>
heroku config:set OANDA_ENV=live
heroku config:set BINANCE_API_KEY=<your-key>
heroku config:set BINANCE_SECRET=<your-secret>
heroku config:set TELEGRAM_BOT_TOKEN=<token>
heroku config:set TELEGRAM_CHAT_ID=<chat-id>
heroku config:set RISK_PER_TRADE_PCT=1.0
# ... add all other env vars
```

### Step 4 – Add Procfile

```bash
echo "web: uvicorn backend.main:app --host 0.0.0.0 --port \$PORT" > Procfile
```

### Step 5 – Deploy

```bash
git add Procfile
git commit -m "add Procfile for Heroku"
git push heroku main
heroku ps:scale web=1
heroku logs --tail
```

> Frontend: Build with `npm run build` and serve via Nginx or the included Docker Compose setup. For Heroku, serve the `build/` directory with a static-file server (e.g. `serve -s build`).

---

## SSL / HTTPS (Production)

For a custom domain with HTTPS, use **Caddy** as a reverse proxy (auto-TLS):

```bash
sudo apt install -y caddy
```

`/etc/caddy/Caddyfile`:
```
yourdomain.com {
    reverse_proxy /api/* localhost:8000
    reverse_proxy /ws/*  localhost:8000
    reverse_proxy *      localhost:3000
}
```

```bash
sudo systemctl restart caddy
```

---

## Resource Requirements

| Component     | Min RAM | CPU  | Disk  |
|---------------|---------|------|-------|
| Backend       | 256 MB  | 0.5  | 1 GB  |
| Frontend      | 64 MB   | —    | 100 MB|
| Database (SQLite) | —   | —    | 500 MB/year |
| **Total**     | **512 MB** | **1 vCPU** | **2 GB** |

A **Hetzner CX11** (€3.29/mo) or **DigitalOcean Basic** ($4/mo) is sufficient.

---

## Backup & Database

The SQLite database is stored at `./data/alpha_bot.db`.

Automated daily backup to S3 (optional):
```bash
# Add to crontab: crontab -e
0 1 * * * aws s3 cp /home/ubuntu/trading-bot/data/alpha_bot.db s3://your-bucket/backups/alpha_bot_$(date +\%Y\%m\%d).db
```

To migrate to PostgreSQL (recommended for high-frequency logging):
```env
DATABASE_URL=postgresql://user:pass@host:5432/alpha_bot
```

No code changes required – SQLAlchemy handles both dialects.
