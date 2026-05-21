# Assistant Telegram Bot

Telegram Business / Secretary bot that replies in personal Telegram chats through OpenRouter AI only.

The bot receives Telegram Business updates, stores the active business connection in SQLite, checks reply permissions, skips the profile owner's own messages, deduplicates updates, and sends replies with `business_connection_id`.

## Features

- Telegram Business / Secretary mode support
- Long polling and webhook modes
- SQLite storage for business connections, chat state, reply counters, and deduplication
- AI-only replies through OpenRouter Chat Completions
- No template fallback: if AI is unavailable, the bot stays silent and logs the error
- Drops old pending Telegram updates on polling startup
- Skips messages from the business connection owner
- Skips duplicate updates/messages
- Skips chats without `can_reply`, disabled connections, paused chats, cooldowns, and daily limits
- Supports one or two outgoing Telegram messages per incoming message
- Uses `bot_profile.json` only as AI context/style/knowledge, not as prepared replies

## Requirements

- Python 3.11+
- Telegram bot token from `@BotFather`
- Telegram Business / Secretary mode enabled for the bot
- The bot connected in Telegram profile settings with `can_reply`
- OpenRouter API key

The project uses only the Python standard library. No external Python packages are required.

## Telegram Setup

1. Create a bot in `@BotFather`.
2. Enable Business / Secretary mode for the bot in BotFather.
3. In Telegram, open profile settings and connect the bot:
   `Settings > Chat Automation`.
4. Grant the bot the `can_reply` right.
5. Choose which chats the bot can access.

Only Telegram Business updates are used for automatic personal-chat replies. Regular private `/commands` are used only for management.

## OpenRouter Setup

Create an API key in OpenRouter and put it into `.env`:

```env
OPENROUTER_API_KEY=sk-or-v1-...
OPENROUTER_ENDPOINT=https://openrouter.ai/api/v1/chat/completions
OPENROUTER_MODEL=openrouter/free
```

`openrouter/free` can hit daily or provider-side rate limits. When that happens, the bot will not send a fallback message. Use a key/account with available quota or set `OPENROUTER_MODEL` to a model available for your account.

## Local Installation

Clone the repository and enter the project directory:

```powershell
git clone https://github.com/<owner>/Assistant-Telegram-Bot.git
cd Assistant-Telegram-Bot
```

Create `.env` from the example:

```powershell
Copy-Item .env.example .env
```

Edit `.env` and set at least:

```env
TELEGRAM_BOT_TOKEN=123456:telegram-token
OPENROUTER_API_KEY=sk-or-v1-your-key
```

Initialize the SQLite database:

```powershell
python -m tg_profile_automation init-db
```

## Configuration

All configuration is loaded from environment variables or `.env`.

Important settings:

```env
BOT_DB_PATH=bot.sqlite3
BOT_PROFILE_PATH=bot_profile.json
COOLDOWN_SECONDS=300
MAX_REPLIES_PER_CHAT_PER_DAY=5
DROP_PENDING_UPDATES_ON_START=true
AI_TEMPERATURE=0.1
AI_MAX_TOKENS=350
AI_TIMEOUT_SECONDS=45
```

`DROP_PENDING_UPDATES_ON_START=true` is recommended for long polling. It prevents the bot from answering old queued Telegram updates after a restart.

Never commit `.env`, local logs, or SQLite databases. They are ignored by `.gitignore`.

## Run With Long Polling

Long polling is the easiest mode for local use:

```powershell
python -m tg_profile_automation poll --log-file bot.current.log
```

Stop the bot in the current terminal with `Ctrl+C`.

If it was started in the background on Windows, find and stop it:

```powershell
Get-CimInstance Win32_Process |
  Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'tg_profile_automation poll' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

## Run As A Webhook Server

Set server values:

```powershell
$env:HOST="0.0.0.0"
$env:PORT="8080"
$env:WEBHOOK_SECRET="change-me"
python -m tg_profile_automation serve
```

Expose the server over HTTPS, then register the webhook:

```powershell
$env:PUBLIC_WEBHOOK_URL="https://example.com/telegram/webhook"
python -m tg_profile_automation set-webhook
```

To remove the webhook:

```powershell
python -m tg_profile_automation delete-webhook
```

## Owner Commands

Send these directly to the bot from the connected owner account:

- `/start` - basic setup/help
- `/connections` - list known business connections
- `/pause <business_connection_id> <chat_id>` - pause auto-replies for a chat
- `/resume <business_connection_id> <chat_id>` - resume auto-replies for a chat
- `/status <business_connection_id> <chat_id>` - inspect chat state

## AI Context

The files that affect AI behavior are:

- `bot_profile.json` - profile, style, knowledge, and safety context
- `tg_profile_automation/profile.py` - loads allowed context sections from `bot_profile.json`
- `tg_profile_automation/ai_client.py` - builds the OpenRouter prompt and sanitizes replies
- `tg_profile_automation/responder.py` - decides how replies are rendered for dispatch

`bot_profile.json` must not be used as a template-reply database. It is background context only.

## Tests

Run all tests:

```powershell
python -m unittest discover -s tests
```

Compile-check the package and tests:

```powershell
python -m compileall tg_profile_automation tests
```

## Troubleshooting

If the bot does not answer:

1. Check that the polling process is running.
2. Check `bot.current.log`.
3. Confirm the business connection is enabled and has `can_reply`.
4. Confirm the sender is not the owner of the business connection.
5. Confirm the chat is not paused and not over daily/cooldown limits.
6. Test OpenRouter directly or check for `429`/quota errors in logs.

Expected AI failure behavior:

- OpenRouter down, rate-limited, empty, or invalid response -> bot sends nothing
- Telegram send failure -> bot logs the error
- Old pending updates after polling restart -> dropped before polling starts
