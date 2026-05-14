# Argus

Telegram-based competitor intelligence agent. Argus watches the **Instagram reels** of competitor accounts you configure, transcribes them, and lets you chat with Claude about what's working in your niche.

## What you get

- **Telegram bot** — chat with Claude (text + voice), backed by persistent memory. Ask things like "what hook formats did @competitor use this month?" or "save this idea for next week".
- **Scout** — weekly automated reel scrape via Apify. New reels get transcribed (Apify built-in, with optional Groq Whisper fallback for missing transcripts) and ranked by engagement rate. Digest of the top reels is pushed to your Telegram.
- **Memory** — long-term notes and facts via an MCP server backed by Postgres. The bot can save and recall on its own.

## Prerequisites

- Docker + Docker Compose
- Node.js 18+ (one-time, for `claude setup-token`)
- Accounts: Telegram bot (via [@BotFather](https://t.me/BotFather)), [Apify](https://console.apify.com/), Claude.ai subscription (Pro or Max)
- Optional: [Groq](https://console.groq.com/) for (a) voice messages to the bot and (b) Whisper fallback when Apify doesn't provide a reel transcript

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
│ (Claude CLI) │     │ (FastMCP)    │     │ (memories, │
└──────┬───────┘     └──────────────┘     │  scout_*)  │
       │                                  └─────▲──────┘
       │  ┌────────────┐                        │
       │  │   scout    │────────────────────────┘
       │  │ (cron)     │
       │  └─────┬──────┘
       │        │
       ▼        ▼
    Telegram (chat + digest)
```

## Cost estimate

Apify charges per scrape. Default config (10 competitors × weekly × 10 posts) ≈ **$3–5/month**. Monitor in [Apify console](https://console.apify.com/billing).

Claude.ai subscription is your usual Pro/Max bill — no extra API costs.

## Troubleshooting

> _Section to fill in once we have user-reported issues._

- **Bot doesn't respond** — check `docker compose logs telegram-bot`; verify `TELEGRAM_ALLOWED_CHAT_IDS` includes your chat ID.
- **Scout digest is empty** — verify all handles in `competitors.yml` are public IG accounts.
- **Claude token expired** — run `./setup.sh --reauth`.

## Status

`v0.1.0-alpha` — scaffold complete, all four services build clean, unit-level checks pass. Not yet end-to-end tested against a real Telegram bot + Apify account + Claude.ai session. Treat as preview: try it, file issues, expect rough edges.

## License

[MIT](./LICENSE)
