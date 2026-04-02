# Telegram Connector — Implementation Plan

## Overview
Add Telegram as a chat channel for AI Agents V2.
Users link their Telegram account once via an opaque token,
then chat with their agent directly from Telegram.

## Architecture

```
User (Telegram) → Telegram Servers → Webhook → TelegramAdapter
                                                      ↓
                                     channel_links lookup (Supabase)
                                                      ↓
                                     orchestrator.process(ChatRequest)
                                                      ↓
                                     TelegramAdapter.send() → User
```

## New Files

```
app/AI_AGENTS_V2/channels/
├── __init__.py
├── linking.py            # Opaque token generation + Redis storage + verification
├── telegram_adapter.py   # TelegramAdapter(ChannelAdapter)
├── telegram_webhook.py   # FastAPI webhook route + bot commands
└── router.py             # Channel API routes (link, status, unlink)
```

## Database — Supabase Migration

```sql
CREATE TABLE channel_links (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    channel_type TEXT NOT NULL CHECK (channel_type IN ('telegram', 'whatsapp')),
    channel_user_id TEXT NOT NULL,     -- telegram chat_id as string
    linked_at TIMESTAMPTZ DEFAULT now(),
    last_active TIMESTAMPTZ,
    is_active BOOLEAN DEFAULT true,
    metadata JSONB DEFAULT '{}',
    UNIQUE(channel_type, channel_user_id)
);

CREATE INDEX idx_channel_links_user_id ON channel_links(user_id);
CREATE INDEX idx_channel_links_lookup ON channel_links(channel_type, channel_user_id)
    WHERE is_active = true;
```

## Phase 1: Linking System (`channels/linking.py`)

### Token Flow
1. Web user calls `POST /v2/channels/link` (authenticated)
2. Generate `secrets.token_urlsafe(32)` — 256-bit opaque token
3. Store in Redis: `channel_link:{token}` → `{user_id, created_at, attempts: 0}` TTL=600s
4. Return deep link: `https://t.me/{BOT_USERNAME}?start={token}`

### Verification Flow (called by webhook)
1. Telegram sends `/start {token}` 
2. Look up `channel_link:{token}` in Redis
3. If not found → expired or invalid — reply error
4. Increment `attempts`, burn token immediately (delete from Redis)
5. Insert/update `channel_links` (user_id + telegram chat_id)
6. Reply confirmation with email masked: "Linked to f***@email.com ✓"

### Security
- `secrets.token_urlsafe(32)` — unguessable
- Single-use: deleted on first attempt (valid or not)
- 10 min TTL
- Confirmation shows masked email for user to verify it's their account
- Webhook verified via `X-Telegram-Bot-Api-Secret-Token` header

## Phase 2: Telegram Adapter (`channels/telegram_adapter.py`)

### Key behaviors
- Parse Telegram `Update` → `IncomingMessage`
- Map `chat.id` → `user_id` via `channel_links` table
- Send `OutgoingMessage` → Telegram `sendMessage`
- Handle Markdown formatting (Telegram uses MarkdownV2 — escape special chars)
- Split messages > 4096 chars
- Send `sendChatAction(typing)` before processing

### Bot commands handled
- `/start {token}` — linking flow
- `/unlink` — deactivate channel_links row
- `/help` — show available commands
- `/status` — show linked account info

## Phase 3: Config additions (`config.py`)

```python
telegram_bot_token: str = ""
telegram_webhook_secret: str = ""   # random string, set in BotFather webhook
telegram_bot_username: str = ""     # e.g. "SpaceCoreBot"
channel_link_ttl: int = 600         # 10 min linking token
telegram_rate_limit: int = 20       # max msgs/min per user
```

## Phase 4: Rate Limiting (Redis)

```
rate:telegram:{chat_id} → counter, TTL=60s
If counter > 20 → reply "Please slow down" and drop message
```

## Phase 5: Register Webhook

```bash
# After deploy:
curl -X POST "https://api.telegram.org/bot{TOKEN}/setWebhook" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://yourapp.com/v2/channels/telegram/webhook",
    "secret_token": "{TELEGRAM_WEBHOOK_SECRET}",
    "allowed_updates": ["message", "callback_query"]
  }'
```

## Environment Variables to Add

```env
TELEGRAM_BOT_TOKEN=
TELEGRAM_WEBHOOK_SECRET=
TELEGRAM_BOT_USERNAME=
```

## Dependencies to Add

```
python-telegram-bot>=21.0    # or just use httpx to call Telegram API directly
```

## Status: PENDING BUILD
