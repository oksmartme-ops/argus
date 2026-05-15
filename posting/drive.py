"""Drive helpers: upload, public-share, URL parsing.

Buffer fetches the video by URL, so any file we feed it must be marked
`anyone:reader`. This module enforces that.
"""
from __future__ import annotations

import logging
import mimetypes
import re
import tempfile
from pathlib import Path
from typing import Optional

from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from google import drive as _drive

log = logging.getLogger(__name__)

# Matches typical Drive URL shapes:
#   /file/d/<ID>/...      — file viewer
#   /open?id=<ID>          — legacy open link
#   ?id=<ID>              — bare query param
_DRIVE_ID_RE = re.compile(
    r"(?:/file/d/|/d/|[?&]id=|/folders/)([a-zA-Z0-9_-]{20,})"
)


def parse_drive_url(url: str) -> Optional[str]:
    """Extract file/folder ID from any Drive URL shape. Returns None if not a Drive URL."""
    m = _DRIVE_ID_RE.search(url)
    return m.group(1) if m else None


def ensure_public(file_id: str) -> dict:
    """Make sure the file is reader-by-anyone. Idempotent. Returns the file metadata
    including webContentLink (used as the Buffer asset URL).
    """
    svc = _drive()
    # Idempotent: existing 'anyone:reader' permission is fine, but creating a
    # duplicate raises. So we check first.
    perms = svc.permissions().list(
        fileId=file_id, fields="permissions(id, type, role)", supportsAllDrives=True,
    ).execute()
    has_anyone = any(
        p.get("type") == "anyone" and p.get("role") in ("reader", "writer")
        for p in perms.get("permissions", [])
    )
    if not has_anyone:
        svc.permissions().create(
            fileId=file_id,
            body={"type": "anyone", "role": "reader"},
            supportsAllDrives=True,
        ).execute()
    return svc.files().get(
        fileId=file_id,
        fields="id, name, mimeType, size, webViewLink, webContentLink",
        supportsAllDrives=True,
    ).execute()


def upload_file(local_path: str, name: Optional[str] = None,
                folder_id: Optional[str] = None, mime: Optional[str] = None) -> dict:
    """Upload a local file to Drive. Returns metadata."""
    p = Path(local_path)
    if not p.is_file():
        raise FileNotFoundError(f"upload source missing: {p}")
    body = {"name": name or p.name}
    if folder_id:
        body["parents"] = [folder_id]
    mt = mime or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    media = MediaFileUpload(str(p), mimetype=mt, resumable=True)
    f = _drive().files().create(
        body=body, media_body=media,
        fields="id, name, mimeType, size, webViewLink, webContentLink, parents",
        supportsAllDrives=True,
    ).execute()
    log.info("drive: uploaded %s → %s (%s)", p.name, f["id"], mt)
    return f


def upload_bytes(content: bytes, name: str, mime: str,
                 folder_id: Optional[str] = None) -> dict:
    """Upload in-memory bytes (e.g. file freshly downloaded from Telegram)."""
    with tempfile.NamedTemporaryFile(suffix=Path(name).suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name
    try:
        return upload_file(tmp_path, name=name, folder_id=folder_id, mime=mime)
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def get_metadata(file_id: str) -> dict:
    return _drive().files().get(
        fileId=file_id,
        fields="id, name, mimeType, size, webViewLink, webContentLink",
        supportsAllDrives=True,
    ).execute()
