"""Content Calendar Google Sheet sync.

Append a row when a post is scheduled, patch the row when status changes.
Sheet ID: CONTENT_CALENDAR_SHEET_ID in .env. If absent, this module logs
and skips — Calendar event + DB row are the source of truth.

Schema (fixed column order, auto-written as header on first push):
  id, created_at, scheduled_at, channel, kind, caption, source_url,
  buffer_post_id, status, live_url, posted_at, error_message, updated_at
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Optional

from googleapiclient.errors import HttpError

from google import sheets as _sheets, credentials

log = logging.getLogger(__name__)

SHEET_NAME = "Posts"  # tab name within the spreadsheet
COLUMNS = [
    "id", "created_at", "scheduled_at", "channel", "kind", "caption",
    "source_url", "buffer_post_id", "status", "live_url", "posted_at",
    "error_message", "updated_at",
]


def _sheet_id() -> Optional[str]:
    sid = os.environ.get("CONTENT_CALENDAR_SHEET_ID", "").strip()
    return sid or None


def _ensure_header(sid: str) -> None:
    """Make sure SHEET_NAME tab exists with the expected header row."""
    svc = _sheets()
    meta = svc.spreadsheets().get(spreadsheetId=sid).execute()
    titles = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if SHEET_NAME not in titles:
        svc.spreadsheets().batchUpdate(
            spreadsheetId=sid,
            body={"requests": [{"addSheet": {"properties": {"title": SHEET_NAME}}}]},
        ).execute()
    # Check header
    r = svc.spreadsheets().values().get(
        spreadsheetId=sid, range=f"{SHEET_NAME}!1:1"
    ).execute()
    current = (r.get("values") or [[]])[0]
    if current[: len(COLUMNS)] != COLUMNS:
        svc.spreadsheets().values().update(
            spreadsheetId=sid, range=f"{SHEET_NAME}!A1",
            valueInputOption="RAW",
            body={"values": [COLUMNS]},
        ).execute()


def _find_row(sid: str, post_id: int) -> Optional[int]:
    """Return 1-indexed sheet row for post_id, or None."""
    svc = _sheets()
    r = svc.spreadsheets().values().get(
        spreadsheetId=sid, range=f"{SHEET_NAME}!A:A"
    ).execute()
    vals = r.get("values") or []
    target = str(post_id)
    for i, row in enumerate(vals):
        if row and row[0] == target:
            return i + 1
    return None


def _row(post: dict) -> list:
    now = datetime.now(timezone.utc).isoformat()
    return [
        str(post["id"]),
        str(post.get("created_at") or now),
        str(post.get("scheduled_at") or ""),
        post.get("channel") or "",
        post.get("kind") or "",
        (post.get("caption") or "")[:500],
        post.get("source_url") or "",
        post.get("buffer_post_id") or "",
        post.get("status") or "",
        post.get("live_url") or "",
        str(post.get("posted_at") or ""),
        post.get("error_message") or "",
        now,
    ]


def push_post(post: dict) -> None:
    """Append or update a post row. Best-effort."""
    sid = _sheet_id()
    if not sid:
        log.debug("sheets: CONTENT_CALENDAR_SHEET_ID unset, skipping")
        return
    try:
        credentials()
    except Exception as e:
        log.debug("sheets: skipping (no creds): %s", e)
        return
    try:
        _ensure_header(sid)
        existing = _find_row(sid, post["id"])
        row = _row(post)
        svc = _sheets()
        if existing:
            rng = f"{SHEET_NAME}!A{existing}"
            svc.spreadsheets().values().update(
                spreadsheetId=sid, range=rng,
                valueInputOption="RAW",
                body={"values": [row]},
            ).execute()
            log.info("sheets: updated post #%s row=%d status=%s",
                     post["id"], existing, post.get("status"))
        else:
            svc.spreadsheets().values().append(
                spreadsheetId=sid, range=f"{SHEET_NAME}!A:A",
                valueInputOption="RAW", insertDataOption="INSERT_ROWS",
                body={"values": [row]},
            ).execute()
            log.info("sheets: appended post #%s status=%s",
                     post["id"], post.get("status"))
    except HttpError as e:
        log.warning("sheets: push_post failed for #%s: %s", post.get("id"), e)
    except Exception as e:
        log.warning("sheets: push_post failed for #%s: %s", post.get("id"), e)
