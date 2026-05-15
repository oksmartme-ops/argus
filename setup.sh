#!/usr/bin/env bash
# Argus — interactive setup
#
# Usage:
#   ./setup.sh                Full setup (env + Claude OAuth)
#   ./setup.sh --reauth       Refresh Argus's Claude OAuth token
#   ./setup.sh --auth-google  Google OAuth (Drive + Sheets + Calendar) for posting/Luna
#   ./setup.sh --add-luna     Append Luna keys to .env (second bot + Notion)

set -euo pipefail

ENV_FILE=".env"
REAUTH=false
AUTH_GOOGLE=false
ADD_LUNA=false

case "${1:-}" in
  --reauth)      REAUTH=true ;;
  --auth-google) AUTH_GOOGLE=true ;;
  --add-luna)    ADD_LUNA=true ;;
esac

# --- helpers -----------------------------------------------------------------

bold()  { printf "\033[1m%s\033[0m\n" "$1"; }
green() { printf "\033[32m%s\033[0m\n" "$1"; }
red()   { printf "\033[31m%s\033[0m\n" "$1" >&2; }
ask() {
  local prompt="$1" default="${2:-}" var
  if [[ -n "$default" ]]; then
    read -rp "$prompt [$default]: " var
    echo "${var:-$default}"
  else
    read -rp "$prompt: " var
    echo "$var"
  fi
}

# --- preflight ---------------------------------------------------------------

bold "Argus setup"
echo

command -v docker >/dev/null 2>&1 || { red "Docker not found. Install: https://docs.docker.com/get-docker/"; exit 1; }
command -v node   >/dev/null 2>&1 || { red "Node.js not found. Install Node 18+: https://nodejs.org/"; exit 1; }

NODE_MAJOR=$(node -p "process.versions.node.split('.')[0]")
if (( NODE_MAJOR < 18 )); then
  red "Node.js 18+ required (found v$NODE_MAJOR)."
  exit 1
fi

if ! command -v claude >/dev/null 2>&1; then
  echo "Claude CLI not found. Install with:"
  echo "    npm install -g @anthropic-ai/claude-code"
  echo
  read -rp "Install now? [Y/n] " answer
  if [[ ! "$answer" =~ ^[Nn]$ ]]; then
    npm install -g @anthropic-ai/claude-code
  else
    exit 1
  fi
fi

# --- Google OAuth path -------------------------------------------------------

if $AUTH_GOOGLE; then
  [[ -f "$ENV_FILE" ]] || { red ".env not found — run ./setup.sh first"; exit 1; }

  SECRETS_DIR="./secrets"
  CLIENT_SECRET="$SECRETS_DIR/google-client-secret.json"
  TOKEN_PATH="$SECRETS_DIR/google-token.json"

  mkdir -p "$SECRETS_DIR"
  chmod 700 "$SECRETS_DIR"

  if [[ ! -f "$CLIENT_SECRET" ]]; then
    bold "Step 1 — OAuth client secret"
    echo "You need a Google OAuth client (Desktop or Web) with these scopes:"
    echo "  - https://www.googleapis.com/auth/drive"
    echo "  - https://www.googleapis.com/auth/spreadsheets"
    echo "  - https://www.googleapis.com/auth/calendar"
    echo
    echo "Create one at: https://console.cloud.google.com/apis/credentials"
    echo "Then paste the JSON file's contents below (end with Ctrl-D)."
    echo
    cat > "$CLIENT_SECRET"
    chmod 600 "$CLIENT_SECRET"
    green "Client secret saved → $CLIENT_SECRET"
    echo
  fi

  bold "Step 2 — Authorize and exchange for refresh token"
  echo "We will run a one-shot Python helper inside a temporary venv."

  python3 -m venv /tmp/argus-google-venv
  /tmp/argus-google-venv/bin/pip install --quiet \
      google-auth google-auth-oauthlib

  AUTH_URL=$(/tmp/argus-google-venv/bin/python - "$CLIENT_SECRET" <<'PY'
import json, os, sys
os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
from google_auth_oauthlib.flow import Flow
SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/calendar",
]
flow = Flow.from_client_secrets_file(sys.argv[1], scopes=SCOPES,
                                      redirect_uri="http://localhost")
url, state = flow.authorization_url(access_type="offline", prompt="consent",
                                     include_granted_scopes="true")
open(".argus_google_flow.json", "w").write(json.dumps({
    "state": state, "code_verifier": flow.code_verifier, "scopes": SCOPES,
}))
print(url)
PY
)
  echo
  echo "Open this URL in any browser, sign in with the Google account that owns"
  echo "the Drive folder / Sheet / Calendar, allow the scopes, then copy the"
  echo "URL you're redirected to (looks like http://localhost/?code=...)."
  echo
  echo "  $AUTH_URL"
  echo
  REDIRECT=$(ask "Paste the full redirect URL (or just the code= value)")

  /tmp/argus-google-venv/bin/python - "$CLIENT_SECRET" "$REDIRECT" "$TOKEN_PATH" <<'PY'
import json, os, sys
os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
from google_auth_oauthlib.flow import Flow
client_secret, redirect, token_path = sys.argv[1], sys.argv[2], sys.argv[3]
state = json.load(open(".argus_google_flow.json"))
flow = Flow.from_client_secrets_file(client_secret, scopes=state["scopes"],
                                      redirect_uri="http://localhost",
                                      state=state["state"])
flow.code_verifier = state["code_verifier"]
arg = redirect.strip()
if arg.startswith(("http://", "https://")):
    flow.fetch_token(authorization_response=arg)
else:
    flow.fetch_token(code=arg)
open(token_path, "w").write(flow.credentials.to_json())
os.chmod(token_path, 0o600)
os.unlink(".argus_google_flow.json")
print(f"saved {token_path}")
PY
  green "Google OAuth complete → $TOKEN_PATH"
  echo
  echo "Restart the posting services:"
  echo "    docker compose up -d --force-recreate posting posting-poller"
  exit 0
fi

# --- add-luna path -----------------------------------------------------------

if $ADD_LUNA; then
  [[ -f "$ENV_FILE" ]] || { red ".env not found — run ./setup.sh first"; exit 1; }

  bold "Adding Luna (second agent: Notion + PDF + design banners)"
  echo
  echo "You need a SEPARATE Telegram bot for Luna (different identity from Argus)."
  echo "Create one via @BotFather, then provide its token below."
  echo
  LUNA_TG=$(ask "Luna's Telegram bot token")
  LUNA_CHATS=$(ask "Allowed chat IDs for Luna (comma-separated, defaults to Argus's)" "")
  echo
  echo "Luna needs its own Claude.ai OAuth — run 'claude setup-token' below."
  read -rp "Press Enter to launch claude setup-token..."
  claude setup-token || true
  echo
  LUNA_CLAUDE=$(ask "Paste Luna's Claude OAuth token")
  echo
  echo "Notion: create an integration at https://notion.so/my-integrations and"
  echo "share your lead-magnet database with it (Connections menu on the DB)."
  echo
  NOTION_TOK=$(ask "Notion integration token")
  NOTION_DB=$(ask "Notion database ID for lead magnets")
  LUNA_DRIVE=$(ask "Drive folder ID for Luna's PDF/banner uploads (optional)" "")

  # Strip existing Luna keys (if any) and append fresh
  grep -vE '^(TELEGRAM_BOT_TOKEN_LUNA|TELEGRAM_ALLOWED_CHAT_IDS_LUNA|CLAUDE_CODE_OAUTH_TOKEN_LUNA|NOTION_TOKEN|NOTION_DATABASE_ID|LUNA_DRIVE_FOLDER_ID)=' \
      "$ENV_FILE" > "$ENV_FILE.tmp" && mv "$ENV_FILE.tmp" "$ENV_FILE"

  cat >> "$ENV_FILE" <<EOF

# Luna (added by ./setup.sh --add-luna)
TELEGRAM_BOT_TOKEN_LUNA=$LUNA_TG
TELEGRAM_ALLOWED_CHAT_IDS_LUNA=$LUNA_CHATS
CLAUDE_CODE_OAUTH_TOKEN_LUNA=$LUNA_CLAUDE
NOTION_TOKEN=$NOTION_TOK
NOTION_DATABASE_ID=$NOTION_DB
LUNA_DRIVE_FOLDER_ID=$LUNA_DRIVE
EOF
  chmod 600 "$ENV_FILE"

  green "Luna keys appended to .env"
  echo
  echo "Start Luna with:"
  echo "    docker compose --profile luna up -d --build"
  echo
  echo "If you haven't yet authorized Google for Drive uploads, also run:"
  echo "    ./setup.sh --auth-google"
  exit 0
fi

# --- reauth path -------------------------------------------------------------

if $REAUTH; then
  [[ -f "$ENV_FILE" ]] || { red ".env not found — run ./setup.sh first"; exit 1; }
  bold "Refreshing Claude OAuth token"
  echo "Run 'claude setup-token' below, sign in via the browser, copy the token."
  echo
  read -rp "Press Enter to launch claude setup-token..."
  claude setup-token || true
  echo
  TOKEN=$(ask "Paste the token from above")
  # Replace token in-place
  if grep -q '^CLAUDE_CODE_OAUTH_TOKEN=' "$ENV_FILE"; then
    sed -i.bak "s|^CLAUDE_CODE_OAUTH_TOKEN=.*|CLAUDE_CODE_OAUTH_TOKEN=$TOKEN|" "$ENV_FILE"
    rm -f "$ENV_FILE.bak"
  else
    echo "CLAUDE_CODE_OAUTH_TOKEN=$TOKEN" >> "$ENV_FILE"
  fi
  green "Token updated. Restart with: docker compose up -d --force-recreate telegram-bot"
  exit 0
fi

# --- full setup --------------------------------------------------------------

if [[ -f "$ENV_FILE" ]]; then
  read -rp ".env already exists. Overwrite? [y/N] " answer
  [[ "$answer" =~ ^[Yy]$ ]] || { echo "Aborted."; exit 0; }
fi

bold "Step 1/3 — Service credentials"
echo
TG_TOKEN=$(ask "Telegram bot token (from @BotFather)")
TG_CHAT_IDS=$(ask "Your Telegram chat ID (from @userinfobot)")
TG_DIGEST=$(ask "Digest chat ID" "$TG_CHAT_IDS")
APIFY=$(ask "Apify token (from console.apify.com/account/integrations)")
GROQ=$(ask "Groq API key (optional, leave empty to skip)" "")

echo
echo "Buffer (optional — posting module). Skip with empty values."
BUFFER_TOKEN=$(ask "Buffer access token (OIDC)" "")
BUFFER_ORG=$(ask "Buffer organization ID" "")
BUFFER_CHANNEL=$(ask "Buffer channel ID (Instagram)" "")
BUFFER_NAMED=$(ask "Buffer channels mapping (name1=id1,name2=id2)" "")
DRIVE_FOLDER=$(ask "Drive folder ID for uploads (optional)" "")
SHEET_ID=$(ask "Content Calendar Google Sheet ID (optional)" "")
CAL_ID=$(ask "Content Calendar GCal ID (optional, auto-created)" "")
CAL_TZ=$(ask "Calendar timezone" "Europe/Kiev")

PG_PASSWORD=$(openssl rand -base64 24 | tr -d '/+=' | head -c 24)

bold "Step 2/3 — Claude.ai authorization"
echo "A browser will open. Sign in to your Claude.ai account, then copy the"
echo "token printed by 'claude setup-token' and paste it below."
echo
read -rp "Press Enter to continue..."
claude setup-token || true
echo
CLAUDE_TOKEN=$(ask "Paste the Claude OAuth token")

cat > "$ENV_FILE" <<EOF
TELEGRAM_BOT_TOKEN=$TG_TOKEN
TELEGRAM_ALLOWED_CHAT_IDS=$TG_CHAT_IDS
TELEGRAM_DIGEST_CHAT_ID=$TG_DIGEST
APIFY_TOKEN=$APIFY
CLAUDE_CODE_OAUTH_TOKEN=$CLAUDE_TOKEN
GROQ_API_KEY=$GROQ
POSTGRES_PASSWORD=$PG_PASSWORD
SCOUT_CRON=0 6 * * 1
BUFFER_ACCESS_TOKEN=$BUFFER_TOKEN
BUFFER_ORG_ID=$BUFFER_ORG
BUFFER_CHANNEL_ID=$BUFFER_CHANNEL
BUFFER_CHANNELS=$BUFFER_NAMED
POSTING_DRIVE_FOLDER_ID=$DRIVE_FOLDER
CONTENT_CALENDAR_SHEET_ID=$SHEET_ID
CONTENT_CALENDAR_ID=$CAL_ID
CONTENT_CALENDAR_TZ=$CAL_TZ
POSTING_POLL_INTERVAL=300
EOF
chmod 600 "$ENV_FILE"

if [[ -n "$BUFFER_TOKEN" ]]; then
  echo
  echo "Buffer configured. Run './setup.sh --auth-google' to authorize Google APIs"
  echo "(Drive/Sheets/Calendar) so the posting module can upload + sync calendar."
fi

bold "Step 3/3 — Edit competitor list"
echo "Opening competitors.yml in \$EDITOR (default: nano)…"
read -rp "Press Enter to open (or Ctrl-C to skip)..."
${EDITOR:-nano} competitors.yml || true

echo
green "Setup complete."
echo
echo "Next:"
echo "    docker compose up -d"
echo
echo "Logs:"
echo "    docker compose logs -f telegram-bot"
