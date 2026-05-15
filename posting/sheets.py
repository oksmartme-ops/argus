"""Reels library Google Sheet — bidirectional source of truth for content.

The sheet has 12 columns (header auto-created on first access):

User-editable                 Bot-managed
─────────────                 ───────────
  video_url                     id
  script           (optional)   scheduled_at
  caption                       posted_at
  channel                       live_url
  status           (draft|      buffer_post_id
                    ready)      error_message
                                updated_at

User adds rows with status=draft / ready. Bot reads via list_reels()
(typically filtered by status='ready'), schedules via Buffer, then writes
back execution columns to the SAME row (matched by `id`).

Sheet ID: CONTENT_CALENDAR_SHEET_ID in .env. Tab name: "Reels".
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

from googleapiclient.errors import HttpError

from google import sheets as _sheets, credentials

log = logging.getLogger(__name__)

SHEET_NAME = "Reels"

COLUMNS = [
    "id", "video_url", "script", "caption", "channel", "status",
    "scheduled_at", "posted_at", "live_url", "buffer_post_id",
    "error_message", "updated_at",
]
COL_IDX = {name: i for i, name in enumerate(COLUMNS)}

USER_OWNED = {"video_url", "script", "caption", "channel"}
BOT_OWNED = {"id", "scheduled_at", "posted_at", "live_url",
             "buffer_post_id", "error_message", "updated_at"}
# status is jointly owned: user sets draft/ready, bot writes the rest

VALID_STATUSES = {"draft", "ready", "scheduled", "posting",
                  "posted", "failed", "canceled"}


def _sheet_id() -> Optional[str]:
    sid = os.environ.get("CONTENT_CALENDAR_SHEET_ID", "").strip()
    return sid or None


def _ensure_tab(sid: str) -> None:
    svc = _sheets()
    meta = svc.spreadsheets().get(spreadsheetId=sid).execute()
    titles = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if SHEET_NAME not in titles:
        svc.spreadsheets().batchUpdate(
            spreadsheetId=sid,
            body={"requests": [{"addSheet": {"properties": {"title": SHEET_NAME}}}]},
        ).execute()
    # Header check
    r = svc.spreadsheets().values().get(
        spreadsheetId=sid, range=f"{SHEET_NAME}!1:1"
    ).execute()
    current = (r.get("values") or [[]])[0]
    if current[: len(COLUMNS)] != COLUMNS:
        svc.spreadsheets().values().update(
            spreadsheetId=sid, range=f"{SHEET_NAME}!A1",
            valueInputOption="RAW", body={"values": [COLUMNS]},
        ).execute()
        log.info("sheets: wrote header to '%s' tab", SHEET_NAME)


def _row_to_dict(row: list, sheet_row_num: int) -> dict:
    """Pad row to COLUMNS length, convert to dict, attach sheet_row_num."""
    padded = list(row) + [""] * (len(COLUMNS) - len(row))
    d = dict(zip(COLUMNS, padded[: len(COLUMNS)]))
    d["_sheet_row"] = sheet_row_num  # 1-indexed including header
    d["id"] = int(d["id"]) if str(d["id"]).strip().isdigit() else None
    return d


def _read_all_rows(sid: str) -> list[dict]:
    """Return every data row (excludes header) with `_sheet_row` attached."""
    svc = _sheets()
    r = svc.spreadsheets().values().get(
        spreadsheetId=sid, range=f"{SHEET_NAME}!A2:Z"
    ).execute()
    vals = r.get("values") or []
    return [_row_to_dict(row, i + 2) for i, row in enumerate(vals) if any(row)]


def _assign_missing_ids(sid: str, rows: list[dict]) -> list[dict]:
    """Backfill `id` column for rows that don't have one. Idempotent."""
    needs_id = [r for r in rows if r["id"] is None]
    if not needs_id:
        return rows
    used_ids = {r["id"] for r in rows if r["id"] is not None}
    next_id = max(used_ids, default=0) + 1
    svc = _sheets()
    updates = []
    for r in needs_id:
        r["id"] = next_id
        updates.append({
            "range": f"{SHEET_NAME}!A{r['_sheet_row']}",
            "values": [[str(next_id)]],
        })
        used_ids.add(next_id)
        next_id += 1
    svc.spreadsheets().values().batchUpdate(
        spreadsheetId=sid,
        body={"valueInputOption": "RAW", "data": updates},
    ).execute()
    log.info("sheets: assigned ids to %d new row(s)", len(needs_id))
    return rows


# ---- public API ----

def list_reels(status_filter: Optional[str] = None,
               statuses: Optional[list[str]] = None) -> list[dict]:
    """Return reels from the library. By default returns everything.

    Args:
        status_filter: single status to filter by, e.g. 'ready'
        statuses: list of statuses (alternative to status_filter)
    """
    sid = _sheet_id()
    if not sid:
        return []
    try:
        credentials()
    except Exception:
        return []
    _ensure_tab(sid)
    rows = _read_all_rows(sid)
    rows = _assign_missing_ids(sid, rows)
    if status_filter:
        rows = [r for r in rows if r["status"] == status_filter]
    elif statuses:
        rows = [r for r in rows if r["status"] in statuses]
    return rows


def get_reel(row_id: int) -> Optional[dict]:
    """Fetch one reel by its `id` column. Returns None if not found."""
    sid = _sheet_id()
    if not sid:
        return None
    try:
        credentials()
    except Exception:
        return None
    _ensure_tab(sid)
    rows = _read_all_rows(sid)
    rows = _assign_missing_ids(sid, rows)
    for r in rows:
        if r["id"] == int(row_id):
            return r
    return None


def update_reel(row_id: int, **fields) -> Optional[dict]:
    """Update arbitrary columns on a row keyed by `id`. Writes updated_at
    automatically. Returns the updated row, or None if not found.
    """
    sid = _sheet_id()
    if not sid:
        return None
    try:
        credentials()
    except Exception:
        return None
    _ensure_tab(sid)
    rows = _read_all_rows(sid)
    rows = _assign_missing_ids(sid, rows)
    target = next((r for r in rows if r["id"] == int(row_id)), None)
    if not target:
        log.warning("sheets: update_reel id=%s not found", row_id)
        return None

    fields["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if "status" in fields and fields["status"] not in VALID_STATUSES:
        raise ValueError(f"invalid status: {fields['status']}")

    updates = []
    for k, v in fields.items():
        if k not in COL_IDX:
            log.warning("sheets: skipping unknown column '%s'", k)
            continue
        col_letter = chr(ord("A") + COL_IDX[k])
        updates.append({
            "range": f"{SHEET_NAME}!{col_letter}{target['_sheet_row']}",
            "values": [[str(v) if v is not None else ""]],
        })
        target[k] = v
    if not updates:
        return target
    _sheets().spreadsheets().values().batchUpdate(
        spreadsheetId=sid,
        body={"valueInputOption": "RAW", "data": updates},
    ).execute()
    log.info("sheets: updated reel #%s fields=%s", row_id, list(fields.keys()))
    return target


def push_post(post: dict) -> None:
    """Compatibility shim: write execution state from a posts-table row
    back to the corresponding sheet row (matched by sheet_row_id stored in
    the post). Used by the poller and by schedule_post.

    Best-effort. Does nothing if post has no sheet_row_id or sheet unset.
    """
    if not post.get("sheet_row_id"):
        return
    fields = {}
    for col in ("scheduled_at", "posted_at", "live_url",
                "buffer_post_id", "error_message", "status"):
        if post.get(col) is not None:
            fields[col] = post[col]
    if not fields:
        return
    try:
        update_reel(int(post["sheet_row_id"]), **fields)
    except Exception as e:
        log.warning("sheets: push_post for sheet_row_id=%s failed: %s",
                    post.get("sheet_row_id"), e)


def append_reel(video_url: str, caption: Optional[str] = None,
                channel: Optional[str] = None, script: Optional[str] = None,
                status: str = "ready") -> dict:
    """Append a new row from an ad-hoc post (Telegram upload / Drive URL
    via natural-language flow) so it appears in the library."""
    sid = _sheet_id()
    if not sid:
        return {"id": None}
    try:
        credentials()
    except Exception:
        return {"id": None}
    _ensure_tab(sid)
    rows = _read_all_rows(sid)
    rows = _assign_missing_ids(sid, rows)
    used = {r["id"] for r in rows if r["id"] is not None}
    new_id = max(used, default=0) + 1
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    row = ["" for _ in COLUMNS]
    row[COL_IDX["id"]] = str(new_id)
    row[COL_IDX["video_url"]] = video_url
    row[COL_IDX["script"]] = script or ""
    row[COL_IDX["caption"]] = caption or ""
    row[COL_IDX["channel"]] = channel or ""
    row[COL_IDX["status"]] = status
    row[COL_IDX["updated_at"]] = now
    _sheets().spreadsheets().values().append(
        spreadsheetId=sid, range=f"{SHEET_NAME}!A:A",
        valueInputOption="RAW", insertDataOption="INSERT_ROWS",
        body={"values": [row]},
    ).execute()
    log.info("sheets: appended reel #%s", new_id)
    return {"id": new_id, "_sheet_row": len(rows) + 2}
