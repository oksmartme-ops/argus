"""Postgres helpers for the posts table.

Schema lives in postgres/init.sql. This module exposes a tiny CRUD surface
used by both server.py (MCP) and poller.py.
"""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Optional

import psycopg

DATABASE_URL = os.environ["DATABASE_URL"]

POST_COLUMNS = [
    "id", "kind", "channel", "caption", "source_url", "drive_file_id",
    "thumbnail_url", "image_urls", "scheduled_at", "buffer_post_id",
    "status", "live_url", "posted_at", "error_message",
    "requested_by_chat_id", "sheet_row_id", "created_at", "updated_at",
]


@contextmanager
def conn():
    c = psycopg.connect(DATABASE_URL, autocommit=True)
    try:
        yield c
    finally:
        c.close()


def _row_to_dict(row) -> dict:
    d = dict(zip(POST_COLUMNS, row))
    # image_urls is JSONB → already python list
    return d


def insert_post(**fields) -> dict:
    cols = []
    placeholders = []
    values = []
    for k, v in fields.items():
        if k not in POST_COLUMNS:
            raise ValueError(f"unknown post column: {k}")
        cols.append(k)
        placeholders.append("%s")
        if k == "image_urls" and v is not None:
            values.append(json.dumps(v))
        else:
            values.append(v)
    sql = (
        f"INSERT INTO posts ({', '.join(cols)}) "
        f"VALUES ({', '.join(placeholders)}) "
        f"RETURNING {', '.join(POST_COLUMNS)}"
    )
    with conn() as c, c.cursor() as cur:
        cur.execute(sql, values)
        return _row_to_dict(cur.fetchone())


def update_post(post_id: int, **fields) -> Optional[dict]:
    if not fields:
        return get_post(post_id)
    fields["updated_at"] = datetime.now(timezone.utc)
    sets = []
    values = []
    for k, v in fields.items():
        if k not in POST_COLUMNS:
            raise ValueError(f"unknown post column: {k}")
        sets.append(f"{k} = %s")
        values.append(v)
    values.append(post_id)
    sql = (
        f"UPDATE posts SET {', '.join(sets)} WHERE id = %s "
        f"RETURNING {', '.join(POST_COLUMNS)}"
    )
    with conn() as c, c.cursor() as cur:
        cur.execute(sql, values)
        row = cur.fetchone()
        return _row_to_dict(row) if row else None


def get_post(post_id: int) -> Optional[dict]:
    with conn() as c, c.cursor() as cur:
        cur.execute(
            f"SELECT {', '.join(POST_COLUMNS)} FROM posts WHERE id = %s",
            (post_id,),
        )
        row = cur.fetchone()
        return _row_to_dict(row) if row else None


def list_posts(status: Optional[str] = None, limit: int = 20) -> list[dict]:
    where = ""
    params: list[Any] = []
    if status:
        where = "WHERE status = %s"
        params.append(status)
    params.append(limit)
    with conn() as c, c.cursor() as cur:
        cur.execute(
            f"SELECT {', '.join(POST_COLUMNS)} FROM posts {where} "
            f"ORDER BY scheduled_at DESC NULLS LAST, id DESC LIMIT %s",
            params,
        )
        return [_row_to_dict(r) for r in cur.fetchall()]


def list_active_for_polling() -> list[dict]:
    """Posts that need a Buffer status check: scheduled or in-flight."""
    with conn() as c, c.cursor() as cur:
        cur.execute(
            f"SELECT {', '.join(POST_COLUMNS)} FROM posts "
            f"WHERE status IN ('scheduled','posting') "
            f"AND buffer_post_id IS NOT NULL "
            f"ORDER BY scheduled_at"
        )
        return [_row_to_dict(r) for r in cur.fetchall()]
