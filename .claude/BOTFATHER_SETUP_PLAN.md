# BotFather Setup Guide

## Step 1: Create the Bot

1. Open Telegram and search for **@BotFather**
2. Send `/newbot`
3. Enter a display name (e.g. `SpaceCore Agent`)
4. Enter a username — must end in `bot` (e.g. `SpaceCoreAgentBot`)
5. BotFather sends you: `HTTP API token: 123456789:ABCdef...`
6. **Save this token** → set as `TELEGRAM_BOT_TOKEN` in your `.env`

## Step 2: Configure the Bot

```
/setdescription  → "Your personal crop monitoring AI agent"
/setabouttext    → "Talk to your SpaceCore farm agent directly from Telegram"
/setuserpic      → Upload your logo
/setcommands     → Paste the following:
```

**Commands to register with BotFather** (via `/setcommands`):
```
start - Link your SpaceCore account
help - Show available commands
status - Show linked account info
unlink - Unlink this Telegram account
```

## Step 3: Generate Webhook Secret

Generate a random string for webhook verification:
```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```
Save as `TELEGRAM_WEBHOOK_SECRET` in `.env`

## Step 4: Set the Webhook

After your app is deployed and running, register the webhook:

```bash
curl -X POST "https://api.telegram.org/bot{YOUR_BOT_TOKEN}/setWebhook" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://your-production-domain.com/v2/channels/telegram/webhook",
    "secret_token": "YOUR_TELEGRAM_WEBHOOK_SECRET",
    "allowed_updates": ["message"],
    "drop_pending_updates": true
  }'
```

Expected response:
```json
{"ok": true, "result": true, "description": "Webhook was set"}
```

## Step 5: Verify Webhook is Active

```bash
curl "https://api.telegram.org/bot{YOUR_BOT_TOKEN}/getWebhookInfo"
```

Look for `"url"` and `"pending_update_count"`.

## Step 6: For Local Development (Testing)

Use **ngrok** to expose your local server:
```bash
ngrok http 8000
# Copy the https URL, e.g. https://abc123.ngrok-free.app
```

Then set webhook to: `https://abc123.ngrok-free.app/v2/channels/telegram/webhook`

Re-run the webhook curl command above with the ngrok URL.

## BotFather Optional Settings

```
/setinline         → Disable (not needed)
/setjoingroups     → Disable (personal agent, no group chats)
/setprivacy        → Enable (bot only sees messages directed at it)
```

## Checklist

- [ ] Bot created → token saved
- [ ] Commands registered with BotFather
- [ ] `TELEGRAM_BOT_TOKEN` in `.env`
- [ ] `TELEGRAM_WEBHOOK_SECRET` in `.env`
- [ ] `TELEGRAM_BOT_USERNAME` in `.env` (without @)
- [ ] App deployed
- [ ] Webhook registered via curl
- [ ] Webhook verified via getWebhookInfo
- [ ] Test: send `/start` to the bot
