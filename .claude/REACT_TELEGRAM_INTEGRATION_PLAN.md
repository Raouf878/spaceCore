# React Frontend ↔ Telegram Integration Plan

## What the Frontend Needs to Do

1. Show a "Chat on Telegram" button (with connection status)
2. On click → call API → get deep link → redirect user to Telegram
3. Show linked/unlinked status
4. Allow user to unlink

## API Endpoints (Backend provides)

| Method | Path | Auth | Response |
|--------|------|------|----------|
| GET | `/v2/channels/status` | JWT | `{telegram: {linked: bool, linked_at, last_active}}` |
| POST | `/v2/channels/link` | JWT | `{deep_link: "https://t.me/BotName?start=TOKEN"}` |
| DELETE | `/v2/channels/unlink/telegram` | JWT | `{success: true}` |

## UI Flow

```
Settings Page / Chat Page
        │
        ├── GET /v2/channels/status
        │       ↓
        │   [linked=false]                [linked=true]
        │       ↓                               ↓
        │  "Chat on Telegram" btn        "Connected to Telegram ✓"
        │  (colored, Telegram blue)      "Last active: 2h ago"
        │       ↓                        "Unlink" button
        │  POST /v2/channels/link
        │       ↓
        │  { deep_link }
        │       ↓
        │  window.open(deep_link)     ← opens Telegram (mobile: app, desktop: web.telegram.org)
        │       ↓
        │  Show: "Telegram opened. Once you press Start in the bot, you're linked!"
        │       ↓
        │  Poll GET /v2/channels/status every 3s for 60s
        │       ↓
        │  Status becomes linked=true → show success state
```

## Component: `TelegramLinkButton.tsx`

```tsx
// Pseudocode structure — not final implementation
// 
// State: status (loading | unlinked | linking | linked)
// 
// On mount: fetch /v2/channels/status
// On "Chat on Telegram" click:
//   1. POST /v2/channels/link → get deep_link
//   2. window.open(deep_link, '_blank')
//   3. Start polling /v2/channels/status every 3s
//   4. On linked=true: stop polling, show success
//   5. Timeout after 60s: stop polling, show "didn't link? try again"
// On "Unlink" click:
//   1. DELETE /v2/channels/unlink/telegram
//   2. Refresh status
```

## Where to Place the Component

**Option A — Settings Page** (recommended for MVP):
```
Settings → Notifications → Connected Channels
  [ Telegram  ] [Connect / Connected ✓]
  [ WhatsApp  ] [Connect / Coming Soon]
```

**Option B — Chat Page**:
```
In the chat sidebar or header:
  "Also available on [Telegram icon]"
```

## Deep Link Behavior by Platform

| Platform | Behavior |
|----------|----------|
| Mobile (iOS/Android) | Opens Telegram app directly |
| Desktop with Telegram installed | Opens Telegram desktop |
| Desktop without Telegram | Opens web.telegram.org |
| `window.open()` | Works for all — opens in new tab/window |

## Polling vs Webhook Callback

**Polling (simpler, MVP):**
- Frontend polls `/v2/channels/status` every 3 seconds after link click
- Stop after 60s or when linked

**WebSocket push (optional, better UX):**
- When Telegram bot receives `/start` and links the account, backend pushes
  an event through existing WebSocket (`/v2/chat/ws/{thread_id}`)
- Frontend listens and updates immediately
- More complex — save for later

## Mobile Deep Link Alternative

For mobile apps (React Native / PWA), use:
```
tg://resolve?domain=BotUsername&start=TOKEN
```
Falls back to `https://t.me/BotUsername?start=TOKEN` for web.

## Environment Variable (Frontend)

```env
VITE_TELEGRAM_BOT_USERNAME=SpaceCoreAgentBot
```

Used to construct the fallback link client-side if needed.

## Checklist

- [ ] `GET /v2/channels/status` endpoint works
- [ ] `POST /v2/channels/link` endpoint works
- [ ] `DELETE /v2/channels/unlink/telegram` endpoint works
- [ ] `TelegramLinkButton` component built
- [ ] Polling logic implemented
- [ ] Success/error states handled
- [ ] Mobile tested (deep link opens Telegram app)
- [ ] `VITE_TELEGRAM_BOT_USERNAME` in frontend `.env`
