#!/usr/bin/env bash
# Render crontab from SCOUT_CRON env, then exec supercronic.
set -euo pipefail

CRON="${SCOUT_CRON:-0 6 * * 1}"
CRONTAB=/app/crontab.rendered

echo "${CRON} python /app/scout.py" > "${CRONTAB}"

echo "Scout starting — schedule: ${CRON}"
exec supercronic -passthrough-logs "${CRONTAB}"
