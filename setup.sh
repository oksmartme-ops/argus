#!/usr/bin/env bash
# Argus — interactive setup
#
# Usage:
#   ./setup.sh           Full setup (env + Claude OAuth)
#   ./setup.sh --reauth  Refresh Claude OAuth token only

set -euo pipefail

ENV_FILE=".env"
REAUTH=false

if [[ "${1:-}" == "--reauth" ]]; then
  REAUTH=true
fi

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
EOF
chmod 600 "$ENV_FILE"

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
