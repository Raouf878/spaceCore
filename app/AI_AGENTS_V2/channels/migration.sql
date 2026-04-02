-- Channel Links: maps external channel user IDs (Telegram, WhatsApp) to SpaceCore user IDs
-- Run once in Supabase SQL editor

CREATE TABLE IF NOT EXISTS channel_links (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    channel_type TEXT NOT NULL CHECK (channel_type IN ('telegram', 'whatsapp')),
    channel_user_id TEXT NOT NULL,       -- e.g. Telegram chat_id as string
    linked_at TIMESTAMPTZ DEFAULT now(),
    last_active TIMESTAMPTZ,
    is_active BOOLEAN DEFAULT true,
    metadata JSONB DEFAULT '{}',         -- stores masked email, display name, etc.
    UNIQUE(channel_type, channel_user_id)
);

CREATE INDEX IF NOT EXISTS idx_channel_links_user_id
    ON channel_links(user_id);

CREATE INDEX IF NOT EXISTS idx_channel_links_lookup
    ON channel_links(channel_type, channel_user_id)
    WHERE is_active = true;
