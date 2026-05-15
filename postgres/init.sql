-- Argus database schema (v1)
--
-- Two concerns live here:
--   1. memories       — long-term notes the bot saves via MCP tools
--   2. scout_*        — competitor scrape state + sent-post dedup
--
-- v1 uses Postgres full-text search (tsvector) for memory recall.
-- Embedding-based search is an obvious v1.1 upgrade — see README.

-- =============================================================================
-- memories — conversational long-term storage
-- =============================================================================

CREATE TABLE memories (
    id          BIGSERIAL PRIMARY KEY,
    text        TEXT NOT NULL,
    tags        TEXT[] NOT NULL DEFAULT '{}',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    text_search TSVECTOR GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED
);

CREATE INDEX memories_text_search_idx ON memories USING GIN (text_search);
CREATE INDEX memories_tags_idx        ON memories USING GIN (tags);
CREATE INDEX memories_created_at_idx  ON memories (created_at DESC);

-- =============================================================================
-- scout_state — per-competitor watermark (last seen post)
-- =============================================================================

CREATE TABLE scout_state (
    competitor_handle TEXT PRIMARY KEY,
    last_post_id      TEXT,
    last_seen_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- =============================================================================
-- scout_posts — post archive (so the bot can answer questions about history)
-- =============================================================================

CREATE TABLE scout_posts (
    post_id           TEXT PRIMARY KEY,
    competitor_handle TEXT NOT NULL,
    post_url          TEXT,
    caption           TEXT,
    transcript        TEXT,
    hook              TEXT,            -- first ~15s of transcript/caption
    likes             INTEGER,
    comments          INTEGER,
    views             INTEGER,
    engagement_rate   REAL,            -- (likes + comments) / views
    duration_seconds  REAL,
    video_url         TEXT,
    posted_at         TIMESTAMPTZ,
    raw               JSONB,           -- full Apify payload for forward-compat
    fetched_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sent_in_digest_at TIMESTAMPTZ
);

CREATE INDEX scout_posts_competitor_idx ON scout_posts (competitor_handle, posted_at DESC);
CREATE INDEX scout_posts_posted_idx     ON scout_posts (posted_at DESC);
CREATE INDEX scout_posts_unsent_idx     ON scout_posts (competitor_handle)
    WHERE sent_in_digest_at IS NULL;

-- =============================================================================
-- chat_sessions — per-Telegram-chat Claude session id (for --resume)
-- =============================================================================

CREATE TABLE chat_sessions (
    chat_id            BIGINT PRIMARY KEY,
    claude_session_id  TEXT,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- =============================================================================
-- posts — Buffer-scheduled reels & carousels (posting module)
-- =============================================================================

CREATE TABLE posts (
    id                    SERIAL PRIMARY KEY,
    kind                  TEXT NOT NULL CHECK (kind IN ('reel','carousel')),
    channel               TEXT NOT NULL,        -- friendly name or raw Buffer channel id
    caption               TEXT,
    source_url            TEXT,                 -- Drive viewer URL (human-friendly)
    drive_file_id         TEXT,                 -- Drive file ID (reels)
    thumbnail_url         TEXT,
    image_urls            JSONB,                -- carousel slides (2..10 public URLs)
    scheduled_at          TIMESTAMPTZ NOT NULL,
    buffer_post_id        TEXT UNIQUE,
    status                TEXT NOT NULL DEFAULT 'scheduled'
                            CHECK (status IN ('scheduled','posting','posted','failed','canceled')),
    live_url              TEXT,                 -- public IG URL once posted
    posted_at             TIMESTAMPTZ,
    error_message         TEXT,
    requested_by_chat_id  BIGINT,               -- Telegram chat to notify on transitions
    sheet_row_id          INTEGER,              -- link back to reels sheet `id` column (NULL for ad-hoc)
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX posts_status_idx       ON posts (status);
CREATE INDEX posts_scheduled_at_idx ON posts (scheduled_at);
CREATE INDEX posts_buffer_idx       ON posts (buffer_post_id);
CREATE INDEX posts_sheet_row_idx    ON posts (sheet_row_id);
