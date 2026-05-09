# Strex OTP Bot

A Telegram bot that lets each user link their own [stexsms.com](https://stexsms.com) account, rent virtual numbers from any range, and receive incoming OTP/SMS messages forwarded to Telegram **in real time**.

## Features

- 🔑 **Per-user Strex accounts** — each Telegram user links their own stexsms email/password from `⚙️ Settings → Link Strex Account`.
- 🔐 **Encrypted credential storage** — passwords are stored at rest with [Fernet](https://cryptography.io/en/latest/fernet/) (AES-128-CBC + HMAC).
- 🔄 **Auto-renewing tokens** — JWT auth tokens are refreshed both *proactively* (~10 min before expiry) and *reactively* (on any `401`/`403`, the original request is retried automatically).
- 📲 **Get numbers from any range** — paste `2327636XXXXXX`, get back `+23276367134` instantly.
- 📨 **Real-time OTP forwarding** — a background poller checks Strex every few seconds (configurable) and forwards new messages to the user with the OTP code highlighted.
- 📜 **OTP & number history** — every issued number and every received OTP is persisted; reviewable from the bot UI.
- 📊 **Live dashboard info** — balance, today/yesterday OTP counts, and earnings without leaving Telegram.
- 🧱 **No external dependencies beyond SQLite** — runs as a single Python process with one file-backed DB.

## Architecture

```
                    ┌─────────────────────────┐
 Telegram user ───▶ │   aiogram v3 dispatcher │
                    │   (FSM + inline kbd UI) │
                    └────┬─────────────┬──────┘
                         │             │
              workflow_data            │
                         ▼             ▼
                ┌────────────────┐  ┌───────────┐
                │ AccountManager │  │  SQLite   │
                │   per-user     │  │ (aiosqlite)│
                │  StrexClient   │  └─────┬─────┘
                └─────┬──────────┘        │
                      │                   │
                      ▼                   │
               ┌───────────────┐          │
               │ httpx → Strex │          │
               │ stexsms.com   │          │
               └───────┬───────┘          │
                       │                  │
                       ▼                  │
            ┌────────────────────────┐    │
            │   OTP poller task      │◀───┘
            │ (5 s interval, async)  │──▶ on_otp() → bot.send_message
            └────────────────────────┘
            ┌────────────────────────┐
            │ Token refresher task   │
            │ (every 60 s, scans     │
            │  all linked accounts)  │
            └────────────────────────┘
```

## Quick start

### 1. Get a Telegram bot token

Talk to [@BotFather](https://t.me/BotFather) on Telegram → `/newbot` → save the token.

### 2. Generate a Fernet key

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### 3. Configure

```bash
cp .env.example .env
# Open .env and fill in BOT_TOKEN and FERNET_KEY (from steps 1 and 2).
```

### 4. Install & run (local)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

python -m strex_bot
```

### 5. Or run with Docker

```bash
docker build -t strex-otp-bot .
docker run -d --name strex-bot \
    -v $PWD/data:/app/data \
    --env-file .env \
    --restart unless-stopped \
    strex-otp-bot
```

### 6. Or deploy on OriHost / Pterodactyl Python egg

The repo ships with `main.py` and `requirements.txt` so the standard parkervcp Python egg (used by OriHost, BotGhost, Sparkedhost, etc.) works out of the box.

In the panel:

1. **File Manager** — upload your code (or set git auto-clone variables).
2. **Startup → Variables**:
   - `App py file` → `main.py`
   - `Requirements file` → `requirements.txt`
   - (optional) `Additional Python packages` → leave blank
3. **File Manager** — create `.env` next to `main.py` with:
   ```
   BOT_TOKEN=<from BotFather>
   FERNET_KEY=<from `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`>
   DB_PATH=data/strex_bot.db
   AUTO_POLL_OTPS=false
   ```
4. **Console → Start**.

If you'd rather use git auto-pull, fill `Git Repo Address`, `Git Branch`, `Git Username`, `Git Access Token` and set `Auto Update=1`.

## Bot UX

```
 /start
   │
   ▼
 ┌────────────── Main menu ──────────────┐
 │ 📲 Get Number    │ 📞 My Numbers       │
 │ 📜 History       │ 📊 Info             │
 │ ⚙️ Settings      │ ℹ️ Help              │
 └───────────────────────────────────────┘
```

- **First-time users** see a welcome screen with a single `🔑 Link Strex Account` button. Linking is a 2-step FSM (email → password). The password message is auto-deleted after a successful login.
- **Get Number** asks for a range pattern (e.g. `2327636XXXXXX`); the bot calls the Strex `getnum/number` endpoint, persists the issued number, and starts polling for OTPs in the background.
- **OTP delivery** is fully automatic — when the poller sees a new SMS for any active number, the user gets a Telegram message with the extracted OTP code highlighted plus the full SMS body.

## Configuration reference

| Var | Default | Description |
|---|---|---|
| `BOT_TOKEN` | *required* | Telegram bot token from BotFather |
| `FERNET_KEY` | *required* | Base64 Fernet key for encrypting Strex passwords at rest |
| `DATABASE_PATH` | `data/strex_bot.db` | SQLite file path |
| `ADMIN_IDS` | `` | Comma-separated Telegram user IDs that should have admin powers (reserved) |
| `POLL_INTERVAL_SECONDS` | `5` | How often to poll Strex for new OTPs on active numbers |
| `TOKEN_REFRESH_LEAD_SECONDS` | `600` | Re-login this many seconds before JWT `exp` |
| `NUMBER_ACTIVE_TTL_SECONDS` | `1200` | Auto-stop polling a number after this many seconds |
| `STREX_BASE_URL` | `https://stexsms.com` | Override only if the Strex API host moves |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `RANGE_ALERTER_ENABLED` | `false` | Enable the platform-wide console feed → Telegram bridge (see below) |
| `RANGE_ALERTER_EMAIL` | `` | Service account email for the alerter (NOT a user account) |
| `RANGE_ALERTER_PASSWORD` | `` | Service account password |
| `RANGE_ALERTER_CHAT_ID` | `0` | Telegram chat id to receive alerts (group ids are negative, e.g. `-1003930987888`) |
| `RANGE_ALERTER_INTERVAL_SECONDS` | `2` | Poll interval — bump to 5–30 if Strex starts returning 429 |
| `RANGE_ALERTER_MAX_PER_POLL` | `10` | Hard cap on alerts per cycle to prevent floods |
| `RANGE_ALERTER_FILTER_APPS` | `` | Comma-list filter (e.g. `WhatsApp,FACEBOOK`); blank = all |
| `RANGE_ALERTER_FILTER_COUNTRIES` | `` | Comma-list filter (e.g. `Cameroon,Nepal`); blank = all |
| `RANGE_ALERTER_FILTER_CARRIERS` | `` | Comma-list filter (e.g. `Nexttel,SierraTel`); blank = all |

## Range Alerter (optional)

The bot can mirror the platform-wide SMS console feed (`/mapi/v1/mdashboard/console/info`) to a Telegram chat. This is **independent** of the per-user OTP flow:

- Logs in once with a dedicated **service account** (so user accounts aren't burned).
- Polls every `RANGE_ALERTER_INTERVAL_SECONDS` (default 2 s).
- Dedupes by entry id (state persisted to `data/range_alerter_state.json`).
- Optionally filters by app / country / carrier (case-insensitive comma lists).
- Caps per-cycle volume via `RANGE_ALERTER_MAX_PER_POLL` to avoid flooding.

Phone numbers in this feed are masked (last 3 digits → `XXX`) — it's a *discovery* feed, not an OTP source.

To enable, set `RANGE_ALERTER_ENABLED=true` plus the service-account credentials and the target chat id, then **add your bot to that chat** with permission to send messages.

## Auto re-login & token refresh — how it works

`StrexClient` enforces both refresh strategies simultaneously:

1. **Reactive** — every `_request()` call automatically catches `401` and `403`, performs a fresh login under a per-client `asyncio.Lock`, and retries the original request exactly once. If the retry also fails, the error is propagated to the user with a friendly message.
2. **Proactive** — `ensure_token()` is called before every API request. If the token's JWT `exp` is within `TOKEN_REFRESH_LEAD_SECONDS` of now (default 10 min), it logs in *before* sending the request.
3. **Background sweep** — a separate `TokenRefresher` task wakes every 60 s and re-logs any user whose token TTL has dropped below 1 hour. This keeps tokens fresh even for users who are not actively interacting with the bot.

If re-login fails because credentials are wrong (the user changed their stexsms password elsewhere), the cached token is cleared and the user is asked to re-link via `⚙️ Settings → 🔑 Link Strex Account`.

## API endpoints used

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/mapi/v1/mauth/login` | Email/password → JWT |
| `GET`  | `/mapi/v1/mdashboard/info` | Balance + stats |
| `POST` | `/mapi/v1/mdashboard/getnum/number` | Allocate a number from a range |
| `GET`  | `/mapi/v1/mdashboard/getnum/info` | Poll messages for issued numbers |
| `GET`  | `/mapi/v1/mdashboard/console/info` | Platform-wide SMS feed (Range Alerter only) |

## Development

```bash
# Lint + format
ruff check . && ruff format --check .

# Type check
mypy strex_bot

# Run tests
pytest -v
```

## Privacy & security notes

- Strex passwords are encrypted with Fernet (AES-128-CBC + HMAC-SHA256) before being written to disk.
- Each Telegram user's data is isolated by `tg_user_id` everywhere in the schema.
- The bot never logs passwords or full JWTs.
- The user's password Telegram message is auto-deleted as soon as the bot reads it.
- Run `/unlink` (or `⚙️ Settings → 🗑 Unlink`) to wipe stored credentials immediately.

## License

MIT
