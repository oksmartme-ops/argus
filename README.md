# Argus

Telegram-based competitor intelligence agent. Argus watches the **Instagram reels** of competitor accounts you configure, transcribes them, and lets you chat with Claude about what's working in your niche.

## What you get

- **Telegram bot** — chat with Claude (text + voice), backed by persistent memory. Ask things like "what hook formats did @competitor use this month?" or "save this idea for next week".
- **Scout** — weekly automated reel scrape via Apify. New reels get transcribed (Apify built-in, with optional Groq Whisper fallback for missing transcripts) and ranked by engagement rate. Digest of the top reels is pushed to your Telegram.
- **Memory** — long-term notes and facts via an MCP server backed by Postgres. The bot can save and recall on its own.
- **Posting** *(optional module)* — schedule reels & carousels to Instagram via Buffer. Drop a Google Drive link or upload a video/photo straight into the chat; the bot will ask for channel, time, caption, then schedule via Buffer and mirror the post to a Google Sheet + Google Calendar. A background poller updates status and pings you when posts go live.

## Prerequisites

- Docker + Docker Compose
- Node.js 18+ (one-time, for `claude setup-token`)
- Accounts: Telegram bot (via [@BotFather](https://t.me/BotFather)), [Apify](https://console.apify.com/), Claude.ai subscription (Pro or Max)
- Optional: [Groq](https://console.groq.com/) for (a) voice messages to the bot and (b) Whisper fallback when Apify doesn't provide a reel transcript
- Optional, for the **posting** module: a Buffer account with an OIDC access token + Google account (Drive + Sheets + Calendar APIs enabled)

## Quick start

```bash
git clone <repo-url> argus && cd argus
./setup.sh
docker compose up -d
```

`setup.sh` walks you through:

1. Collecting Telegram, Apify, and (optional) Groq tokens
2. Running `claude setup-token` to authorize Claude.ai access
3. Editing `competitors.yml` with the Instagram handles you want to monitor

## Configuration

| File              | What it controls                                                      |
| ----------------- | --------------------------------------------------------------------- |
| `.env`            | All secrets and runtime settings. Created by `setup.sh`.              |
| `competitors.yml` | List of IG handles to monitor + digest formatting.                    |
| `telegram-bot/CLAUDE.md` | System prompt — adapt persona, niche, language, tone.          |

After editing `competitors.yml`: `docker compose restart scout`.
After editing `telegram-bot/CLAUDE.md`: `docker compose restart telegram-bot`.

## Operations

```bash
# Tail logs across all services
docker compose logs -f

# One service only
docker compose logs -f telegram-bot

# Refresh Claude OAuth token (when it expires, ~1 year)
./setup.sh --reauth

# Run Scout now (without waiting for cron)
docker compose exec scout python scout.py --run-now

# Database shell
docker compose exec postgres psql -U argus -d argus
```

## Architecture

```
┌──────────────┐     ┌──────────────┐     ┌────────────┐
│ telegram-bot │────▶│  mcp-memory  │────▶│ postgres   │
│ (Claude CLI) │  ┌─▶│ (FastMCP)    │     │ (memories, │
└──────┬───────┘  │  └──────────────┘     │  scout_*,  │
       │          │  ┌──────────────┐     │  posts)    │
       │          └─▶│   posting    │────▶│            │
       │             │ (FastMCP)    │     └─────▲──────┘
       │             └──────┬───────┘           │
       │  ┌────────────┐    │ Buffer + Drive    │
       │  │   scout    │────┘ + Sheets + GCal   │
       │  │ (cron)     │────────────────────────┘
       │  └─────┬──────┘    ┌──────────────────┐
       │        │           │ posting-poller   │
       ▼        ▼           │ (Buffer status → │
    Telegram (chat + digest) │ DB + Sheet + Cal)│
                            └──────────────────┘
```

## Posting module

Enable by setting `BUFFER_ACCESS_TOKEN`, `BUFFER_ORG_ID`, and at least one of `BUFFER_CHANNEL_ID` / `BUFFER_CHANNELS` in `.env`, then run the Google OAuth flow:

```bash
./setup.sh --auth-google
docker compose up -d --force-recreate posting posting-poller
```

The Google client secret (Desktop or Web OAuth client from [Google Cloud Console](https://console.cloud.google.com/apis/credentials)) is requested interactively and stored at `./secrets/google-client-secret.json`. The refresh token is saved to `./secrets/google-token.json` and mounted into the `posting` + `posting-poller` containers.

**Usage:** in Telegram, send Argus a Drive URL or upload a video / photo directly. The bot will ask for `channel`, `scheduled_at` (ISO-8601), and `caption`, then call `schedule_post`. You'll get a confirmation with the post ID; the poller pings you again when it goes live or fails.

Posts are mirrored to:
- **Postgres** `posts` table (source of truth)
- **Google Sheet** (`CONTENT_CALENDAR_SHEET_ID`) — appended/updated row per post
- **Google Calendar** (`CONTENT_CALENDAR_ID`, auto-created on first post if blank) — colored event per post date

## Cost estimate

Apify charges per scrape. Default config (10 competitors × weekly × 10 posts) ≈ **$3–5/month**. Monitor in [Apify console](https://console.apify.com/billing).

Claude.ai subscription is your usual Pro/Max bill — no extra API costs.

## Troubleshooting

> _Section to fill in once we have user-reported issues._

- **Bot doesn't respond** — check `docker compose logs telegram-bot`; verify `TELEGRAM_ALLOWED_CHAT_IDS` includes your chat ID.
- **Scout digest is empty** — verify all handles in `competitors.yml` are public IG accounts.
- **Claude token expired** — run `./setup.sh --reauth`.
- **Buffer schedule fails with "RestProxyError"** — Buffer rejected the asset; the most common cause is the Drive file not being public. The posting module sets `anyone:reader` automatically but Drive-shared-drive files require the shared drive admin to allow link-sharing.
- **Google API error "invalid_grant"** — refresh token was revoked. Re-run `./setup.sh --auth-google`.

## Status

`v0.1.0-alpha` — scaffold complete, all four services build clean, unit-level checks pass. Not yet end-to-end tested against a real Telegram bot + Apify account + Claude.ai session. Treat as preview: try it, file issues, expect rough edges.

## License

[MIT](./LICENSE)
