"""Argus posting MCP server.

FastMCP tools:
  - schedule_post(kind, channel, scheduled_at, caption, source_url=None,
                  drive_file_id=None, telegram_file_id=None, image_urls=None,
                  thumbnail_url=None, requested_by_chat_id=None)
  - list_posts(status=None, limit=20)
  - get_post(post_id)
  - cancel_post(post_id)

Behavior:
  * Resolves source → public Drive URL (uploads if telegram_file_id given,
    marks file anyone:reader either way).
  * Calls Buffer to schedule.
  * Writes a row to the posts table.
  * Best-effort push to Content Calendar sheet + Google Calendar event.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

import requests
from fastmcp import FastMCP

import buffer
import db
import drive
import gcal
import sheets

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
log = logging.getLogger("posting")

HOST = os.environ.get("MCP_HOST", "0.0.0.0")
PORT = int(os.environ.get("MCP_PORT", "3200"))
POSTING_DRIVE_FOLDER_ID = os.environ.get("POSTING_DRIVE_FOLDER_ID", "").strip() or None

mcp = FastMCP("argus-posting")


def _resolve_source(source_url: Optional[str], drive_file_id: Optional[str],
                    telegram_file_id: Optional[str], default_name: str = "reel.mp4"
                    ) -> tuple[str, str, dict]:
    """Return (public_url, drive_file_id, drive_metadata)."""
    if telegram_file_id:
        meta = _fetch_from_telegram(telegram_file_id, default_name)
        public = drive.ensure_public(meta["id"])
        return public.get("webContentLink") or public["webViewLink"], public["id"], public
    if drive_file_id:
        public = drive.ensure_public(drive_file_id)
        return public.get("webContentLink") or public["webViewLink"], public["id"], public
    if source_url:
        fid = drive.parse_drive_url(source_url)
        if not fid:
            raise ValueError(
                f"source_url is not a Drive URL: {source_url}. "
                "Pass a https://drive.google.com/... link or use telegram_file_id."
            )
        public = drive.ensure_public(fid)
        return public.get("webContentLink") or public["webViewLink"], fid, public
    raise ValueError("must provide one of: source_url, drive_file_id, telegram_file_id")


def _fetch_from_telegram(file_id: str, suggested_name: str) -> dict:
    """Download a file from Telegram → upload to Drive → return metadata."""
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    info = requests.get(
        f"https://api.telegram.org/bot{token}/getFile",
        params={"file_id": file_id}, timeout=30,
    ).json()
    if not info.get("ok"):
        raise RuntimeError(f"telegram getFile failed: {info}")
    fp = info["result"]["file_path"]
    url = f"https://api.telegram.org/file/bot{token}/{fp}"
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    # Use Telegram's original filename if present, else suggested
    name = fp.split("/")[-1] or suggested_name
    # Infer mime from extension
    import mimetypes
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return drive.upload_bytes(r.content, name=name, mime=mime,
                              folder_id=POSTING_DRIVE_FOLDER_ID)


@mcp.tool()
def schedule_post(
    kind: str,
    channel: str,
    scheduled_at: str,
    caption: str,
    source_url: Optional[str] = None,
    drive_file_id: Optional[str] = None,
    telegram_file_id: Optional[str] = None,
    image_urls: Optional[list[str]] = None,
    thumbnail_url: Optional[str] = None,
    requested_by_chat_id: Optional[int] = None,
    sheet_row_id: Optional[int] = None,
) -> dict:
    """Schedule a Buffer post (reel or carousel).

    Args:
      kind: 'reel' or 'carousel'
      channel: friendly name (resolved via BUFFER_CHANNELS) or raw Buffer channel ID
      scheduled_at: ISO-8601 with timezone offset, e.g. '2026-05-20T10:00:00+02:00'
      caption: full IG caption (hashtags inline)
      source_url: public Drive URL OR a video URL Buffer can fetch (reel)
      drive_file_id: Drive file ID (reel) — alternative to source_url
      telegram_file_id: file_id from Telegram (reel or single image) — bot will
        download and upload to Drive automatically
      image_urls: for kind='carousel' — list of 2..10 public image URLs
      thumbnail_url: optional thumbnail for reels
      requested_by_chat_id: chat ID to notify when status changes

    Returns the created posts row.
    """
    if kind not in ("reel", "carousel"):
        raise ValueError("kind must be 'reel' or 'carousel'")

    if kind == "reel":
        public_url, fid, meta = _resolve_source(
            source_url, drive_file_id, telegram_file_id,
        )
        result = buffer.schedule_reel(
            channel=channel, due_at=scheduled_at, caption=caption,
            video_url=public_url, thumbnail_url=thumbnail_url,
        )
        row = db.insert_post(
            kind="reel", channel=channel, caption=caption,
            source_url=meta.get("webViewLink") or public_url,
            drive_file_id=fid, thumbnail_url=thumbnail_url,
            scheduled_at=scheduled_at,
            buffer_post_id=result["buffer_post_id"],
            status=result.get("status") or "scheduled",
            requested_by_chat_id=requested_by_chat_id,
            sheet_row_id=sheet_row_id,
        )
    else:
        if not image_urls:
            raise ValueError("carousel requires image_urls (2..10 public URLs)")
        # If caller passed Drive URLs, normalize each to public webContentLink
        public_imgs = []
        for u in image_urls:
            fid = drive.parse_drive_url(u)
            if fid:
                m = drive.ensure_public(fid)
                public_imgs.append(m.get("webContentLink") or m["webViewLink"])
            else:
                public_imgs.append(u)
        result = buffer.schedule_carousel(
            channel=channel, due_at=scheduled_at, caption=caption,
            image_urls=public_imgs,
        )
        row = db.insert_post(
            kind="carousel", channel=channel, caption=caption,
            source_url=image_urls[0],
            image_urls=image_urls,
            scheduled_at=scheduled_at,
            buffer_post_id=result["buffer_post_id"],
            status=result.get("status") or "scheduled",
            requested_by_chat_id=requested_by_chat_id,
            sheet_row_id=sheet_row_id,
        )

    # If this is an ad-hoc post (no sheet_row_id), append a row to the
    # reels library sheet so it shows up there too. Then push execution
    # status back via push_post.
    if not sheet_row_id:
        try:
            appended = sheets.append_reel(
                video_url=row.get("source_url") or "",
                caption=row.get("caption"),
                channel=row.get("channel"),
                status=row.get("status") or "scheduled",
            )
            if appended.get("id"):
                row = db.update_post(row["id"], sheet_row_id=appended["id"]) or row
        except Exception as e:
            log.warning("scheduler: append to sheet failed: %s", e)

    sheets.push_post(row)
    gcal.push_post(row)

    log.info("scheduled %s #%s buffer=%s due=%s sheet_row=%s",
             row["kind"], row["id"], row["buffer_post_id"], row["scheduled_at"],
             row.get("sheet_row_id"))
    return row


@mcp.tool()
def list_posts(status: Optional[str] = None, limit: int = 20) -> list[dict]:
    """List posts, newest first. Filter by status if given
    (scheduled / posting / posted / failed / canceled)."""
    return db.list_posts(status=status, limit=limit)


@mcp.tool()
def get_post(post_id: int) -> Optional[dict]:
    """Fetch a single post by id."""
    return db.get_post(post_id)


@mcp.tool()
def cancel_post(post_id: int) -> dict:
    """Cancel a scheduled post — calls Buffer delete + flips status to canceled."""
    row = db.get_post(post_id)
    if not row:
        raise ValueError(f"post #{post_id} not found")
    if row["status"] not in ("scheduled", "posting"):
        return {"ok": False, "reason": f"cannot cancel post in status={row['status']}"}
    if row.get("buffer_post_id"):
        result = buffer.cancel(row["buffer_post_id"])
        if not result.get("ok"):
            return {"ok": False, "reason": f"buffer: {result.get('error')}"}
    row = db.update_post(post_id, status="canceled")
    sheets.push_post(row)
    gcal.push_post(row)
    return {"ok": True, "post": row}


@mcp.tool()
def list_reels(status: Optional[str] = "ready") -> list[dict]:
    """List reels from the Google Sheet library.

    Default filters to status='ready' — the rows the user has marked as
    finalized and waiting to be scheduled. Pass status=None for all rows,
    or any of: draft, ready, scheduled, posting, posted, failed, canceled.

    Returns rows with: id, video_url, script, caption, channel, status,
    scheduled_at, posted_at, live_url, buffer_post_id, error_message,
    updated_at.
    """
    return sheets.list_reels(status_filter=status)


@mcp.tool()
def get_reel(row_id: int) -> Optional[dict]:
    """Fetch one reel from the Sheet library by its id."""
    return sheets.get_reel(row_id)


@mcp.tool()
def schedule_from_sheet(
    row_id: int,
    scheduled_at: str,
    channel: Optional[str] = None,
    requested_by_chat_id: Optional[int] = None,
) -> dict:
    """Schedule a reel that's already drafted in the Sheet library.

    Reads the row by `row_id`, uses its video_url, caption, and channel
    (overrideable via the channel arg), schedules via Buffer, then writes
    execution status (scheduled_at, buffer_post_id, status='scheduled')
    back to the same row.

    The row must have status in {ready, draft}. Errors if missing video_url
    or caption.
    """
    reel = sheets.get_reel(row_id)
    if not reel:
        raise ValueError(f"reel #{row_id} not found in sheet")

    if reel["status"] not in ("ready", "draft"):
        raise ValueError(
            f"reel #{row_id} has status={reel['status']}; can only schedule "
            f"from 'ready' or 'draft'"
        )
    if not reel.get("video_url"):
        raise ValueError(f"reel #{row_id} has no video_url")
    if not reel.get("caption"):
        raise ValueError(f"reel #{row_id} has no caption")

    chan = channel or reel.get("channel")
    if not chan:
        raise ValueError(
            f"reel #{row_id} has no channel column set and no override given"
        )

    return schedule_post(
        kind="reel",
        channel=chan,
        scheduled_at=scheduled_at,
        caption=reel["caption"],
        source_url=reel["video_url"],
        requested_by_chat_id=requested_by_chat_id,
        sheet_row_id=row_id,
    )


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host=HOST, port=PORT)
