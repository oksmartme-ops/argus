"""Google Calendar sync for scheduled/posted Buffer posts.

Best-effort: failures log warning, never raise.

Events are keyed by `private.extendedProperties.agent_item_id = post-<id>`
so we can patch on update instead of creating duplicates.

Color convention:
  Peacock (7) = scheduled   (blue)
  Sage    (2) = posted      (green)
  Tomato  (11) = failed      (red)
  delete      = canceled
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from googleapiclient.errors import HttpError

from google import calendar as _cal, credentials

log = logging.getLogger(__name__)

TIMEZONE = os.environ.get("CONTENT_CALENDAR_TZ", "Europe/Kiev")
_CAL_ID_CACHE: Optional[str] = None

_COLOR = {"scheduled": "7", "posted": "2", "failed": "11"}


def _ensure_calendar() -> str:
    """Return the content calendar ID, creating it if needed."""
    global _CAL_ID_CACHE
    if _CAL_ID_CACHE:
        return _CAL_ID_CACHE
    cal_id = os.environ.get("CONTENT_CALENDAR_ID", "").strip()
    if cal_id:
        _CAL_ID_CACHE = cal_id
        return cal_id
    # Auto-create calendar named "Content"
    svc = _cal()
    items = svc.calendarList().list().execute().get("items", [])
    for c in items:
        if c.get("summary") == "Content":
            _CAL_ID_CACHE = c["id"]
            return _CAL_ID_CACHE
    new_cal = svc.calendars().insert(body={
        "summary": "Content",
        "description": "Argus posting calendar — reels & carousels",
        "timeZone": TIMEZONE,
    }).execute()
    _CAL_ID_CACHE = new_cal["id"]
    log.info("gcal: created calendar 'Content' id=%s — set CONTENT_CALENDAR_ID=%s in .env",
             _CAL_ID_CACHE, _CAL_ID_CACHE)
    return _CAL_ID_CACHE


def _key(post_id: int) -> str:
    return f"post-{post_id}"


def _build_event(post: dict) -> Optional[dict]:
    status = post.get("status", "")
    if status not in _COLOR:
        return None
    # Use posted_at if posted, else scheduled_at
    when = post.get("posted_at") if status == "posted" else post.get("scheduled_at")
    if not when:
        return None
    date_str = str(when)[:10]

    kind = post.get("kind", "post")
    emoji = {"reel": "📱", "carousel": "🎠"}.get(kind, "📤")
    short_cap = (post.get("caption") or "")[:50]
    title = f"{emoji} {kind.title()} #{post['id']}" + (f" — {short_cap}" if short_cap else "")

    lines = []
    if post.get("channel"):
        lines.append(f"Channel: {post['channel']}")
    if post.get("caption"):
        lines.append(f"Caption: {post['caption'][:300]}")
    if post.get("source_url"):
        lines.append(f"Source: {post['source_url']}")
    if post.get("live_url"):
        lines.append(f"Live: {post['live_url']}")
    if post.get("buffer_post_id"):
        lines.append(f"Buffer: {post['buffer_post_id']}")
    if post.get("error_message"):
        lines.append(f"Error: {post['error_message']}")

    return {
        "summary": title,
        "description": "\n".join(lines),
        "start": {"date": date_str},
        "end":   {"date": date_str},
        "colorId": _COLOR[status],
        "extendedProperties": {"private": {"agent_item_id": _key(post["id"])}},
    }


def _find_event(cal_id: str, post_id: int) -> Optional[str]:
    try:
        result = _cal().events().list(
            calendarId=cal_id,
            privateExtendedProperty=f"agent_item_id={_key(post_id)}",
            showDeleted=False, singleEvents=True, maxResults=1,
        ).execute()
        items = result.get("items", [])
        return items[0]["id"] if items else None
    except HttpError as e:
        log.warning("gcal: find_event error: %s", e)
        return None


def push_post(post: dict) -> None:
    """Create/update/delete a calendar event for a post row. Best-effort."""
    try:
        credentials()  # raises if token missing
    except Exception as e:
        log.debug("gcal: skipping push (no creds): %s", e)
        return
    try:
        cal_id = _ensure_calendar()
        status = post.get("status", "")
        post_id = post["id"]

        if status == "canceled":
            ev = _find_event(cal_id, post_id)
            if ev:
                _cal().events().delete(calendarId=cal_id, eventId=ev).execute()
                log.info("gcal: deleted post #%s (canceled)", post_id)
            return

        body = _build_event(post)
        if body is None:
            return
        ev_id = _find_event(cal_id, post_id)
        if ev_id:
            _cal().events().patch(calendarId=cal_id, eventId=ev_id, body=body).execute()
            log.info("gcal: updated post #%s status=%s date=%s",
                     post_id, status, body["start"]["date"])
        else:
            _cal().events().insert(calendarId=cal_id, body=body).execute()
            log.info("gcal: created post #%s status=%s date=%s",
                     post_id, status, body["start"]["date"])
    except Exception as e:
        log.warning("gcal: push_post failed for #%s: %s", post.get("id"), e)
