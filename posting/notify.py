"""Send a Telegram message — used by the poller to notify the user
when a post transitions to posted/failed.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

import requests

log = logging.getLogger(__name__)

_TIMEOUT = 10


def send(chat_id: int, text: str, parse_mode: Optional[str] = None) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token or not chat_id:
        return
    try:
        payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
        if parse_mode:
            payload["parse_mode"] = parse_mode
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json=payload, timeout=_TIMEOUT,
        )
        if not r.ok:
            log.warning("notify: tg http %s: %s", r.status_code, r.text[:200])
    except Exception as e:
        log.warning("notify: send failed: %s", e)
