# Argus posting module — agent install guide

This file is for an AI coding agent (Claude Code, Cursor agent, etc.) that has been pointed at this branch to add the posting module to a user's already-running Argus instance. The user runs Argus locally via `docker compose`.

Read this end-to-end before changing anything.

---

## 0. What this module does

Adds the ability to schedule Instagram reels & carousels to Buffer from inside the Telegram chat. Two new services, one new table, seven MCP tools exposed to the existing telegram-bot:

- `posting` service — FastMCP server on port `3200`. Tools: `schedule_post`, `list_posts`, `get_post`, `cancel_post`, **`list_reels`**, **`get_reel`**, **`schedule_from_sheet`**.
- `posting-poller` service — `while True` loop, every `POSTING_POLL_INTERVAL` seconds checks Buffer for status changes, updates DB + Google Sheet (`Reels` tab) + Google Calendar, sends Telegram notification on transitions
- `posts` table in the existing Argus Postgres (execution queue)
- file upload handlers on the telegram-bot (video / document / photo)

The Google Sheet acts as a **bidirectional reels library**:
- User-editable columns: `video_url`, `script`, `caption`, `channel`, `status` (draft/ready)
- Bot-managed columns: `id`, `scheduled_at`, `posted_at`, `live_url`, `buffer_post_id`, `error_message`, `updated_at`
- User says "запости #5" → bot reads the row, schedules via Buffer, writes back execution status to the same row
- Ad-hoc posts (Drive URL or TG upload via chat) also land as new rows in the library

Single Google OAuth user authorizes Drive + Sheets + Calendar — one revocation point.

---

## 1. Prerequisites the user must provide

Ask the user for each of these. **Do not invent values.** If something is missing, stop and ask.

### Required to enable posting at all

| Key | What it is | Where the user finds it |
|---|---|---|
| `BUFFER_ACCESS_TOKEN` | OIDC long-lived token | <https://publish.buffer.com/account/apps> → create app → copy OIDC token |
| `BUFFER_ORG_ID` | Buffer organization ID | Buffer GraphQL Explorer or first query response |
| `BUFFER_CHANNEL_ID` *or* `BUFFER_CHANNELS` | Instagram channel ID(s) | Buffer Publish → channel settings; for multi-channel use `name1=id1,name2=id2` |

### Required for the Google integration (Drive upload + public-share)

| Key | What it is |
|---|---|
| OAuth client secret JSON (Desktop type) | From Google Cloud Console → APIs & Services → Credentials → Create OAuth client → Desktop. Has Drive, Sheets, Calendar APIs enabled in the same project. |
| The Google account that will own the OAuth (typically the user's working Google account, NOT personal) | They sign in during the browser step of `setup.sh --auth-google`. |

### Optional but recommended

| Key | What happens if empty |
|---|---|
| `POSTING_DRIVE_FOLDER_ID` | Telegram-uploaded files land in Drive root instead of a dedicated folder |
| `CONTENT_CALENDAR_SHEET_ID` | Sheet library disabled — only the ad-hoc chat flow works (no `list_reels` / `schedule_from_sheet`). Posts still scheduled. |
| `CONTENT_CALENDAR_ID` | A new Calendar named "Content" is auto-created on first scheduled post; the ID is logged — back-fill into `.env` after first run |
| `CONTENT_CALENDAR_TZ` | Defaults to `Europe/Kiev` |
| `POSTING_POLL_INTERVAL` | Defaults to 300 seconds |

---

## 2. Install steps

The user has Argus checked out at some `<argus_dir>` with a working `.env` and `docker compose up -d` running. Stay in that directory.

### 2.1. Update code

```bash
git fetch origin
git checkout feat/posting     # or whatever branch carries this module
git pull
```

### 2.2. Add Buffer & Google env keys to .env

Append to the existing `.env` (do NOT overwrite — it has the user's Telegram + Apify + Claude tokens):

```ini
BUFFER_ACCESS_TOKEN=<from user>
BUFFER_ORG_ID=<from user>
BUFFER_CHANNEL_ID=<from user>            # single-channel
BUFFER_CHANNELS=                         # OR multi: name1=id1,name2=id2
POSTING_DRIVE_FOLDER_ID=                 # optional
CONTENT_CALENDAR_SHEET_ID=               # optional
CONTENT_CALENDAR_ID=                     # leave empty; auto-created
CONTENT_CALENDAR_TZ=Europe/Kiev
POSTING_POLL_INTERVAL=300
```

If the user prefers, run `./setup.sh` again — it now asks for these and appends them. It will overwrite `.env`, so first **back it up** if there are values the user doesn't want re-typed.

### 2.3. Run Google OAuth

```bash
./setup.sh --auth-google
```

This script:
1. Prompts for the OAuth client secret JSON (paste contents, Ctrl-D) → saves to `./secrets/google-client-secret.json`
2. Generates an auth URL → user opens in browser, signs in, allows scopes
3. Browser redirects to `http://localhost/?code=...` (the page won't load — that's fine)
4. User pastes the full redirect URL back → script exchanges for refresh token → saves to `./secrets/google-token.json`

The `./secrets/` directory is mounted into both `posting` and `posting-poller` containers.

### 2.4. Build & start

```bash
docker compose up -d --build
```

Two new containers should appear: `argus-posting-1` and `argus-posting-poller-1`. The existing `telegram-bot` is restarted because its env now includes `MCP_POSTING_URL`.

### 2.5. Validate

Run each of these and confirm output:

```bash
# All services healthy
docker compose ps

# Posting MCP came up
docker compose logs posting --tail 30 | grep -i 'listening\|started\|error'

# Poller loop is alive
docker compose logs posting-poller --tail 20

# Google token works
docker compose exec posting python -c \
  "from google import drive; print(drive().about().get(fields='user').execute())"
# Expect: {'user': {'emailAddress': '<user-email>', ...}}

# Buffer token works (None response means "no post with that id" — fine, no auth error)
docker compose exec posting python -c "import buffer; print(buffer.get_status('test'))"

# DB schema is in place
docker compose exec postgres psql -U argus -d argus -c '\d posts'
```

If `posts` table is missing, the user already had a pre-migration Postgres volume. Run:

```bash
docker compose exec postgres psql -U argus -d argus < postgres/init.sql
```

(The `CREATE TABLE` for `posts` is idempotent only via manual replay; `init.sql` only runs on a fresh data volume.)

### 2.6. End-to-end smoke test

Ask the user to send the bot any small Drive video URL with a near-future schedule (`+5 minutes`). The bot should:

1. Confirm channel + time + caption
2. Reply with a post id
3. After Buffer fires it, ~2-3 min later poller sends a confirmation with the live IG link

If step 2 fails, check `docker compose logs posting` — most common is Drive file not public (the module sets `anyone:reader` automatically; failure means it's a Shared Drive with restricted link-sharing).

---

## 3. Files this module touches

New (in `posting/`):
- `Dockerfile`, `requirements.txt`
- `google.py` — shared Drive/Sheets/Calendar service factory
- `drive.py` — upload, public-share, URL → file_id parsing
- `buffer.py` — Buffer GraphQL (schedule_reel, schedule_carousel, get_status, cancel)
- `gcal.py` — Calendar event push
- `sheets.py` — Content Calendar sheet append/update
- `db.py` — `posts` table CRUD
- `notify.py` — Telegram sendMessage helper (for the poller)
- `server.py` — FastMCP server, tool definitions
- `poller.py` — polling loop

Modified:
- `docker-compose.yml` — adds `posting` + `posting-poller` services, adds `MCP_POSTING_URL` to telegram-bot
- `postgres/init.sql` — adds `posts` table
- `.env.example` — documents new env keys
- `setup.sh` — adds `--auth-google` subcommand and Buffer/Drive/Calendar prompts
- `telegram-bot/bot.py` — media (video/document/photo) handler
- `telegram-bot/claude_runner.py` — wires the second MCP server when `MCP_POSTING_URL` is set
- `telegram-bot/CLAUDE.md` — adds posting flow instructions
- `README.md` — adds posting section
- `.gitignore` — ignores `secrets/`

---

## 4. Common failures and what to do

| Symptom | Fix |
|---|---|
| `docker compose up` complains about `secrets/` not existing | Run `./setup.sh --auth-google` first; it creates the dir |
| `posting` logs `Google OAuth token at /app/secrets/google-token.json is invalid` | Refresh: `./setup.sh --auth-google` again |
| `posting` logs `BUFFER_ACCESS_TOKEN and BUFFER_ORG_ID must be set` | env not propagated; check `.env` is in the same dir as `docker-compose.yml` |
| `posts` table missing after build | See 2.5 above — replay init.sql manually |
| Bot doesn't react to file upload | `docker compose logs telegram-bot | grep 'media from'` — if absent, chat ID not in `TELEGRAM_ALLOWED_CHAT_IDS` |
| Buffer mutation fails with `RestProxyError: Unable to fetch asset` | Drive file is in a Shared Drive that disallows link-sharing — user must move the file to My Drive, or have the SD admin enable link-sharing |
| Calendar events not appearing | `CONTENT_CALENDAR_ID` empty? It's auto-created on first post. Check `posting` logs for `gcal: created calendar 'Content' id=...` — paste that id into `.env` and restart |

---

## 5. Do NOT

- Do not edit existing services' code (mcp-memory, scout) to add posting logic. The module is fully self-contained.
- Do not regenerate `POSTGRES_PASSWORD` — that wipes the existing memories/scout data.
- Do not commit `secrets/` or `.env`.
- Do not call `claude setup-token` again unless the user asks for re-auth — Claude OAuth is unrelated to Google OAuth.

---

## 6. After install — what the user can do

Tell the user (in their language):

> "Я додав модуль постингу. Скинь у бот Drive-посилання на reel або відео прямо в чат — він спитає канал/дату/час/підпис і запостить через Buffer. Кожні 5 хв я перевіряю статус і напишу тобі, коли пост вийде в IG. Можна `покажи заплановані пости` чи `скасуй пост #5`. Календар-події з'являться у твоєму Google Calendar, рядки у Sheet — якщо налаштовано."

If they enabled multi-channel, mention the channel names from `BUFFER_CHANNELS`. If they skipped Sheet/Calendar, mention only that posts will be tracked in Telegram + Postgres.
