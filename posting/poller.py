"""Buffer status poller.

Loops every POSTING_POLL_INTERVAL seconds (default 300):
  * SELECT posts WHERE status IN ('scheduled','posting') AND buffer_post_id IS NOT NULL
  * For each, fetch Buffer status
  * If state transitioned, UPDATE posts + best-effort push to Sheet + Calendar
  * On transition to posted/failed, send a Telegram message to requested_by_chat_id

Single-shot mode: `python poller.py --once` runs one pass and exits — handy for
debug or external cron.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time

import buffer
import db
import gcal
import notify
import sheets

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
log = logging.getLogger("poller")

INTERVAL = int(os.environ.get("POSTING_POLL_INTERVAL", "300"))


# Buffer post status enum (as observed): scheduled, sending, sent, failed, draft, ...
# We map them to our internal vocabulary.
def _map_status(buffer_status: str, has_link: bool) -> str:
    s = (buffer_status or "").lower()
    if s in ("scheduled", "draft"):
        return "scheduled"
    if s in ("sending", "sending_now", "in_progress"):
        return "posting"
    if s in ("sent", "posted", "success") or has_link:
        return "posted"
    if s in ("failed", "error"):
        return "failed"
    return "scheduled"  # unknown → keep polling


def _notify_transition(post: dict, new_status: str, live_url: str | None, err: str | None) -> None:
    cid = post.get("requested_by_chat_id")
    if not cid:
        return
    kind = post.get("kind") or "post"
    pid = post["id"]
    if new_status == "posted":
        url = live_url or "(no link yet)"
        notify.send(cid, f"✅ {kind.title()} #{pid} опубліковано: {url}")
    elif new_status == "failed":
        notify.send(cid, f"❌ {kind.title()} #{pid} не запостився: {err or 'unknown error'}")


def poll_once() -> int:
    active = db.list_active_for_polling()
    log.info("poller: checking %d active post(s)", len(active))
    transitions = 0
    for post in active:
        try:
            status = buffer.get_status(post["buffer_post_id"])
            if not status:
                log.warning("poller: buffer post %s not found, marking failed",
                            post["buffer_post_id"])
                updated = db.update_post(
                    post["id"], status="failed",
                    error_message="buffer post not found",
                )
                sheets.push_post(updated)
                gcal.push_post(updated)
                _notify_transition(updated, "failed", None, "buffer post not found")
                transitions += 1
                continue

            new_status = _map_status(status["status"], bool(status.get("external_link")))
            if new_status == post["status"] and not status.get("external_link"):
                continue  # no change

            fields = {"status": new_status}
            if status.get("external_link") and not post.get("live_url"):
                fields["live_url"] = status["external_link"]
            if status.get("sent_at") and not post.get("posted_at"):
                fields["posted_at"] = status["sent_at"]
            if status.get("error_message"):
                fields["error_message"] = status["error_message"]
            updated = db.update_post(post["id"], **fields)
            sheets.push_post(updated)
            gcal.push_post(updated)
            _notify_transition(updated, new_status,
                               fields.get("live_url"), fields.get("error_message"))
            transitions += 1
            log.info("poller: post #%s %s → %s", post["id"], post["status"], new_status)
        except Exception as e:
            log.warning("poller: error on post #%s: %s", post.get("id"), e)
    return transitions


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--once", action="store_true", help="run one pass and exit")
    args = p.parse_args()

    if args.once:
        poll_once()
        return 0

    log.info("poller: starting, interval=%ds", INTERVAL)
    while True:
        try:
            poll_once()
        except Exception as e:
            log.exception("poller: unhandled error: %s", e)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    sys.exit(main())
