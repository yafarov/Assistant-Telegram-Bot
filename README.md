# Assistant Telegram Bot

AI-бот для личных Telegram-переписок, который может отвечать людям вместо вас.

После обновлений Telegram Business появилась возможность подключать бота к личным чатам профиля. Этот проект использует эту возможность: бот получает входящие сообщения, понимает контекст владельца и отвечает так, будто пишет сам человек. В него можно загрузить личность, стиль общения, факты о себе и правила поведения — всё это хранится локально в `bot_profile.json` и используется как контекст для AI.

Проще говоря: это персональный Telegram-ассистент, который помогает не терять диалоги, поддерживать переписку и отвечать людям в вашем стиле.

Технически бот получает `business_message` updates от Telegram, проверяет права `can_reply`, не отвечает владельцу профиля, дедуплицирует сообщения и отправляет ответы через `business_connection_id`. Ответы генерируются только через AI API. Если OpenRouter недоступен, бот ничего не отправляет и только пишет ошибку в лог.

## Возможности

- поддержка Telegram Business / Secretary Mode
- режим long polling для локального запуска
- режим webhook server для деплоя
- хранение `business_connection`, состояния чатов и дедупликации в SQLite
- ответы только через OpenRouter Chat Completions
- отсутствие fallback на шаблонные ответы
- автоматический сброс старых pending updates при старте polling
- защита от ответов на сообщения владельца business connection
- проверка `can_reply`, disabled connection, paused chat, cooldown и daily limit
- отправка одного или двух Telegram-сообщений в ответ на одно входящее
- локальный контекст личности и стиля через `bot_profile.json`

## Как это работает

```text
Telegram Business update
        |
        v
Dispatcher
        |
        +-- проверка business_connection
        +-- проверка can_reply
        +-- проверка владельца профиля
        +-- дедупликация update/message
        +-- проверка pause/cooldown/daily limit
        |
        v
OpenRouter AI
        |
        v
sendMessage + business_connection_id
```

## Требования

- Python 3.11+
- Telegram bot token от `@BotFather`
- включенный Telegram Business / Secretary Mode для бота
- подключение бота в Telegram profile settings
- право `can_reply`
- OpenRouter API key

Проект использует только стандартную библиотеку Python. Устанавливать зависимости через `pip` не нужно.

## Быстрый старт

Клонировать репозиторий:

```powershell
git clone https://github.com/<owner>/Assistant-Telegram-Bot.git
cd Assistant-Telegram-Bot
```

Создать `.env`:

```powershell
Copy-Item .env.example .env
```

Создать локальный файл контекста из безопасного примера:

```powershell
Copy-Item bot_profile.example.json bot_profile.json
```

Заполнить минимум два значения:

```env
TELEGRAM_BOT_TOKEN=replace-with-telegram-bot-token
OPENROUTER_API_KEY=sk-or-v1-your-key
```

Инициализировать базу:

```powershell
python -m tg_profile_automation init-db
```

Запустить long polling:

```powershell
python -m tg_profile_automation poll --log-file bot.current.log
```

## Настройка Telegram

1. Создать бота через `@BotFather`.
2. Включить для него Business / Secretary Mode.
3. В Telegram открыть настройки профиля.
4. Подключить бота в разделе `Settings > Chat Automation`.
5. Выдать боту право `can_reply`.
6. Выбрать чаты, в которых бот может работать.

Бот отвечает только на новые входящие `business_message` от других людей. Сообщения владельца профиля игнорируются.

## Настройка OpenRouter

В `.env` должны быть указаны:

```env
OPENROUTER_API_KEY=sk-or-v1-your-key
OPENROUTER_ENDPOINT=https://openrouter.ai/api/v1/chat/completions
OPENROUTER_MODEL=openrouter/free
```

По умолчанию используется `openrouter/free`. У free-моделей бывают дневные лимиты и временные provider-side rate limits. Если OpenRouter возвращает ошибку, бот не отправляет fallback-сообщение.

## Переменные окружения

Основные настройки:

```env
TELEGRAM_BOT_TOKEN=replace-with-telegram-bot-token
BOT_DB_PATH=bot.sqlite3
BOT_PROFILE_PATH=bot_profile.json

OPENROUTER_API_KEY=sk-or-v1-replace_me
OPENROUTER_ENDPOINT=https://openrouter.ai/api/v1/chat/completions
OPENROUTER_MODEL=openrouter/free

COOLDOWN_SECONDS=300
MAX_REPLIES_PER_CHAT_PER_DAY=5
DROP_PENDING_UPDATES_ON_START=true

AI_TEMPERATURE=0.1
AI_MAX_TOKENS=350
AI_TIMEOUT_SECONDS=45
```

Для webhook:

```env
HOST=0.0.0.0
PORT=8080
WEBHOOK_PATH=/telegram/webhook
WEBHOOK_SECRET=replace-with-random-secret
PUBLIC_WEBHOOK_URL=https://example.com/telegram/webhook
```

## Запуск

### Long polling

Подходит для локального запуска и тестирования:

```powershell
python -m tg_profile_automation poll --log-file bot.current.log
```

Остановить в текущем терминале:

```powershell
Ctrl+C
```

Если бот запущен в фоне на Windows:

```powershell
Get-CimInstance Win32_Process |
  Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'tg_profile_automation poll' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

### Webhook

Запустить сервер:

```powershell
$env:HOST="0.0.0.0"
$env:PORT="8080"
$env:WEBHOOK_SECRET="change-me"
python -m tg_profile_automation serve
```

Зарегистрировать webhook:

```powershell
$env:PUBLIC_WEBHOOK_URL="https://example.com/telegram/webhook"
python -m tg_profile_automation set-webhook
```

Удалить webhook:

```powershell
python -m tg_profile_automation delete-webhook
```

## Команды владельца

Команды отправляются напрямую боту от аккаунта владельца:

```text
/start
/connections
/pause <business_connection_id> <chat_id>
/resume <business_connection_id> <chat_id>
/status <business_connection_id> <chat_id>
```

Описание:

- `/connections` показывает известные business connections
- `/pause` отключает автоответы в конкретном чате
- `/resume` включает автоответы обратно
- `/status` показывает состояние чата

## Контекст AI

На поведение AI влияют:

- `bot_profile.json` — локальная личность, стиль, знания и safety rules
- `bot_profile.example.json` — обезличенный пример структуры профиля для репозитория
- `tg_profile_automation/profile.py` — загрузка контекста
- `tg_profile_automation/ai_client.py` — prompt building, OpenRouter client, sanitize reply
- `tg_profile_automation/responder.py` — подготовка одного или двух сообщений

`bot_profile.json` не является базой шаблонных ответов. Это только фоновый контекст для AI. Файл `bot_profile.json` добавлен в `.gitignore`, потому в нем обычно хранятся личные данные. В репозиторий добавляется только `bot_profile.example.json`.

## Структура проекта

```text
tg_profile_automation/
  app.py            # CLI, polling, webhook server
  config.py         # настройки и .env
  dispatcher.py     # маршрутизация Telegram updates
  responder.py      # should_reply и render_replies
  ai_client.py      # OpenRouter client и prompt
  profile.py        # загрузка локального bot_profile.json
  storage.py        # SQLite
  telegram_api.py   # Telegram Bot API wrapper

tests/
  test_ai_client.py
  test_dispatcher.py
  test_telegram_api.py

bot_profile.example.json
.env.example
README.md
```

## Тесты

Запустить тесты:

```powershell
python -m unittest discover -s tests
```

Проверить компиляцию:

```powershell
python -m compileall tg_profile_automation tests
```

## Диагностика

Если бот не отвечает:

1. Проверить, что polling-процесс запущен.
2. Посмотреть `bot.current.log`.
3. Проверить, что OpenRouter API key рабочий.
4. Проверить, нет ли `429 rate limit` от OpenRouter.
5. Проверить, что business connection включен.
6. Проверить, что есть право `can_reply`.
7. Проверить, что сообщение пришло не от владельца профиля.
8. Проверить, что чат не paused.
9. Проверить cooldown и daily limit.

Нормальное поведение при ошибке AI:

```text
OpenRouter недоступен или вернул пустой ответ
        |
        v
бот ничего не отправляет
        |
        v
ошибка пишется в лог
```

## Безопасность

Не коммитить:

- `.env`
- `bot_profile.json`
- `bot.sqlite3`
- `*.log`
- реальные API keys и Telegram tokens

Эти файлы уже добавлены в `.gitignore`.
