# Luna module — agent install guide

For an AI coding agent adding Luna (second agent: Notion + PDF + design banners) to a user's already-running Argus instance.

Read this end-to-end before changing anything.

---

## 0. What this module does

Adds a **second Telegram agent** named Luna. She lives in a different Telegram bot from Argus, has her own Claude identity, but shares Argus's long-term memory (`mcp-memory` server). Her job is to produce finished artifacts — she does NOT post to Instagram.

Two new services (compose profile `luna` — opt-in):

- `luna-bot` — Telegram bot + Claude CLI. Clone of `telegram-bot/` with Luna's `CLAUDE.md` identity.
- `luna-mcp` — FastMCP server on port `3300`. Tools:
  - **Notion**: `create_lead_magnet(title, content, ...)`, `list_lead_magnets(status=None)`, `update_lead_magnet(page_id, ...)`
  - **PDF**: `render_pdf(html, name, ...)` — Playwright/Chromium HTML→PDF → Drive upload → shareable link
  - **Banner**: `list_templates()`, `render_banner(template_name, data, ...)` — Jinja2 HTML template + Playwright screenshot → PNG → Drive

Luna does **NOT** connect to the `posting` MCP server. By design — she creates artifacts, the user separately tells Argus to publish them.

---

## 1. Prerequisites the user must provide

| Key | What it is | Where the user gets it |
|---|---|---|
| `TELEGRAM_BOT_TOKEN_LUNA` | Second Telegram bot token | @BotFather — create a new bot, separate from Argus |
| `CLAUDE_CODE_OAUTH_TOKEN_LUNA` | Long-lived Claude.ai token for Luna's identity | `claude setup-token` (separate from Argus's) |
| `NOTION_TOKEN` | Notion integration token | <https://www.notion.so/my-integrations> → create internal integration → copy the secret. **Must explicitly share the lead-magnet database with this integration** (Connections menu on the DB page) |
| `NOTION_DATABASE_ID` | Target Notion DB for lead magnets | Open the DB → `Share` → `Copy link` → ID is the segment after the last `/` and before `?` |
| `TELEGRAM_ALLOWED_CHAT_IDS_LUNA` *(optional)* | Allow-list for Luna's chat | Defaults to Argus's `TELEGRAM_ALLOWED_CHAT_IDS` if blank |
| `LUNA_DRIVE_FOLDER_ID` *(optional)* | Drive folder for Luna's PDFs/banners | Drive URL → folder ID. Files go to root if empty. |

### Notion database schema

The database **must have** these properties for `create_lead_magnet` to populate them. If missing, only `Name` is required; extra properties Luna passes to a DB that doesn't have them will fail.

| Property name | Type |
|---|---|
| `Name` (title) | Title (required) |
| `Status` | Status (options: `Draft`, `Ready`, `Published`, `old`) |
| `Topic` | Rich text |
| `Reference` | URL |
| `Reel` | URL |

If the user's existing DB uses different property names, edit `luna-mcp/notion.py` (`_build_properties` and `list_lead_magnets`) accordingly — that's the cleanest fix.

### Google OAuth

Luna shares the same `./secrets/google-token.json` as the posting module (single OAuth user delegation, same revocation point). If the user hasn't run `./setup.sh --auth-google` yet for posting, they need to do it now — same command, same prompts.

---

## 2. Install steps

The user has Argus checked out at some `<argus_dir>` with a working `.env` and `docker compose up -d` running.

### 2.1. Update code

```bash
git fetch origin
git checkout feat/posting        # the branch carrying both posting and Luna
# or feat/luna if separated
git pull
```

### 2.2. Add Luna env keys

```bash
./setup.sh --add-luna
```

Interactive prompts collect the four required keys plus optional folder ID. The script also runs `claude setup-token` for Luna's separate Claude OAuth.

If the user already authorized Google for posting, no extra step. Otherwise:

```bash
./setup.sh --auth-google
```

### 2.3. Build & start with the Luna profile

```bash
docker compose --profile luna up -d --build
```

Note the `--profile luna` flag — without it, the Luna services don't start. Argus and posting services come up with or without the profile.

### 2.4. Validate

```bash
# Two new containers
docker compose ps | grep luna

# Luna-MCP came up
docker compose logs luna-mcp --tail 30 | grep -i 'listening\|started\|error'

# Notion token + DB reachable
docker compose exec luna-mcp python -c \
  "import notion; print(notion.list_lead_magnets()[:3])"

# Playwright/Chromium loaded
docker compose exec luna-mcp python -c \
  "from playwright.sync_api import sync_playwright; \
   import asyncio; \
   from pdf import render_pdf; \
   r = render_pdf('<h1>Hello</h1>', 'test.pdf'); \
   print(r)"

# Luna-bot replied to /start in her Telegram chat
```

### 2.5. End-to-end smoke test

In Luna's Telegram chat, ask: `Зроби мені простий лід-магніт: 3 помилки в перший рік IG`. Luna should:

1. Draft section structure, ask for sign-off
2. Call `create_lead_magnet` — return a Notion URL
3. Optionally ask if user wants a PDF — call `render_pdf` → Drive URL

---

## 3. Files this module touches

New:

- `luna-bot/` — clone of `telegram-bot/` with Luna's `CLAUDE.md`. Same code (bot.py, claude_runner.py, sessions.py, voice.py) — only env vars differ.
- `luna-mcp/Dockerfile` (Python + Chromium + Playwright)
- `luna-mcp/requirements.txt`
- `luna-mcp/google.py` — same as posting/google.py (shared OAuth)
- `luna-mcp/drive.py` — upload helper
- `luna-mcp/notion.py` — adapted from the host's notion_tools.py: markdown→Notion blocks parser + page CRUD
- `luna-mcp/pdf.py` — Playwright HTML→PDF
- `luna-mcp/banner.py` — Jinja2 + Playwright HTML→PNG
- `luna-mcp/server.py` — FastMCP server tying it all together
- `luna-mcp/templates/{quote_card,tip_list,cta_card}.{html,md}` — starter banner templates with schema docs

Modified:

- `docker-compose.yml` — adds `luna-bot` and `luna-mcp` services under profile `luna`
- `.env.example` — documents Luna keys
- `setup.sh` — adds `--add-luna` subcommand
- `README.md` — adds Luna section

---

## 4. Common failures and fixes

| Symptom | Fix |
|---|---|
| `docker compose --profile luna up` fails with "NOTION_TOKEN is required" | The required `:?` placeholder in docker-compose triggered. User didn't run `./setup.sh --add-luna`, or .env got stripped. |
| `luna-mcp` healthcheck fails: `Could not find authorization, you may be missing a header` | Notion API rejected the token — most often the database wasn't shared with the integration. User opens the DB in Notion → `...` menu → Connections → adds Luna's integration. |
| `notion.exceptions.APIResponseError: property does not exist` | DB schema doesn't have one of the properties Luna passes (`Status`/`Topic`/`Reference`/`Reel`). Either add them to the DB, or edit `notion.py` `_build_properties` to skip them. |
| `pdf` render fails: `Browser closed unexpectedly` | Out of memory — Chromium needs ~500MB. Increase Docker memory limit or add `--shm-size=1gb` to the luna-mcp service. |
| `banner` template not found | User asked for a template that doesn't exist in `templates/`. The error message includes the available list. To add a custom template, drop `<name>.html` (Jinja2) + `<name>.md` (schema doc) into `luna-mcp/templates/`. |
| Banner looks wrong (fonts missing) | Google Fonts CDN was rate-limited or unreachable. Re-run; or self-host the font in the template. |
| Luna and Argus see each other's memories — was that intentional? | Yes. Both bots connect to the same `mcp-memory:3100/mcp` server. This is by design — when Argus saves "competitor X uses hook format Y", Luna sees it when designing a banner on that topic. |

---

## 5. Do NOT

- Don't give Luna access to the `posting` MCP server. By design she only creates artifacts; the user separately tells Argus to publish.
- Don't reuse Argus's Telegram bot token — Luna needs her own identity to be useful in chat.
- Don't reuse Argus's Claude OAuth — each agent needs its own subscription session.
- Don't commit `secrets/` or `.env`.

---

## 6. After install — what the user can do

Tell the user (in their language):

> "Luna в окремому Telegram-боті. Пиши їй: 'зроби лід-магніт про X', 'зроби банер з цитатою Y', 'згенеруй PDF з цього тексту'. Вона створює артефакти і дає посилання на Drive/Notion. Якщо хочеш потім запостити банер в IG — кажи Argus у її чаті 'запости цей файл'. Memory спільна, так що Luna пам'ятає що ви обговорювали з Argus."
