"""Buffer GraphQL client — schedule_post / get_status / cancel_post.

Endpoint: https://api.buffer.com/graphql
Auth:     Authorization: Bearer $BUFFER_ACCESS_TOKEN  (OIDC long-lived token)

Channel + org IDs come from env. Caller supplies the public Drive URL
(Buffer fetches the asset itself, so the URL must be world-readable).
"""
from __future__ import annotations

import logging
import os
from typing import Optional

import requests

log = logging.getLogger(__name__)

GRAPHQL_URL = "https://api.buffer.com/graphql"
TIMEOUT = 30


def _env() -> dict:
    token = os.environ.get("BUFFER_ACCESS_TOKEN", "").strip()
    org = os.environ.get("BUFFER_ORG_ID", "").strip()
    if not token or not org:
        raise RuntimeError(
            "BUFFER_ACCESS_TOKEN and BUFFER_ORG_ID must be set in .env"
        )
    return {"token": token, "org": org}


def _channel_id(name_or_id: str) -> str:
    """Resolve a channel — accepts either a raw channel ID (passes through)
    or a friendly name from BUFFER_CHANNELS env (format: name1=id1,name2=id2).
    """
    mapping = {}
    raw = os.environ.get("BUFFER_CHANNELS", "")
    for part in raw.split(","):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            mapping[k.strip()] = v.strip()
    if name_or_id in mapping:
        return mapping[name_or_id]
    # Fallback: single default channel
    default = os.environ.get("BUFFER_CHANNEL_ID", "").strip()
    if default and not mapping:
        return default
    # Assume it's already a Buffer channel ID
    return name_or_id


def _gql(query: str, variables: dict) -> dict:
    env = _env()
    r = requests.post(
        GRAPHQL_URL,
        headers={"Authorization": f"Bearer {env['token']}",
                 "Content-Type": "application/json"},
        json={"query": query, "variables": variables},
        timeout=TIMEOUT,
    )
    try:
        body = r.json()
    except Exception:
        raise RuntimeError(f"buffer http {r.status_code}: {r.text[:500]}")
    if r.status_code != 200:
        raise RuntimeError(f"buffer http {r.status_code}: {body}")
    if body.get("errors"):
        raise RuntimeError(f"buffer graphql errors: {body['errors']}")
    return body["data"]


CREATE_POST_REEL = """
mutation CreatePost($input: CreatePostInput!) {
  createPost(input: $input) {
    __typename
    ... on PostActionSuccess {
      post { id status dueAt sentAt externalLink }
    }
    ... on NotFoundError       { message }
    ... on UnauthorizedError   { message }
    ... on UnexpectedError     { message }
    ... on LimitReachedError   { message }
    ... on InvalidInputError   { message }
    ... on RestProxyError      { message code link }
  }
}
"""


def schedule_reel(channel: str, due_at: str, caption: str,
                  video_url: str, thumbnail_url: Optional[str] = None) -> dict:
    """Schedule an IG reel. due_at is ISO-8601 with offset."""
    variables = {
        "input": {
            "channelId": _channel_id(channel),
            "schedulingType": "automatic",
            "mode": "customScheduled",
            "dueAt": due_at,
            "text": caption,
            "assets": {
                "videos": [{
                    "url": video_url,
                    **({"thumbnailUrl": thumbnail_url} if thumbnail_url else {}),
                }]
            },
            "metadata": {
                "instagram": {"type": "reel", "shouldShareToFeed": True}
            },
        }
    }
    return _create(variables)


def schedule_carousel(channel: str, due_at: str, caption: str,
                      image_urls: list[str]) -> dict:
    """Schedule an IG carousel (2..10 images)."""
    if not 2 <= len(image_urls) <= 10:
        raise ValueError("carousel must have 2..10 images")
    variables = {
        "input": {
            "channelId": _channel_id(channel),
            "schedulingType": "automatic",
            "mode": "customScheduled",
            "dueAt": due_at,
            "text": caption,
            "assets": {
                "images": [{"url": u} for u in image_urls]
            },
            "metadata": {
                "instagram": {"type": "carousel", "shouldShareToFeed": True}
            },
        }
    }
    return _create(variables)


def _create(variables: dict) -> dict:
    data = _gql(CREATE_POST_REEL, variables)
    cp = data.get("createPost") or {}
    if cp.get("__typename") != "PostActionSuccess":
        msg = cp.get("message") or str(cp)
        raise RuntimeError(f"buffer createPost {cp.get('__typename')}: {msg}")
    post = cp["post"]
    return {
        "buffer_post_id": post["id"],
        "status": post.get("status"),
        "due_at": post.get("dueAt"),
        "external_link": post.get("externalLink"),
    }


POST_QUERY = """
query Post($input: PostInput!) {
  post(input: $input) {
    id status dueAt sentAt externalLink shareMode
    error { message }
  }
}
"""


def get_status(buffer_post_id: str) -> Optional[dict]:
    data = _gql(POST_QUERY, {"input": {"id": buffer_post_id}})
    post = data.get("post")
    if not post:
        return None
    return {
        "buffer_post_id": post["id"],
        "status": post["status"],
        "due_at": post.get("dueAt"),
        "sent_at": post.get("sentAt"),
        "external_link": post.get("externalLink"),
        "error_message": (post.get("error") or {}).get("message"),
    }


DELETE_POST = """
mutation DeletePost($input: DeletePostInput!) {
  deletePost(input: $input) {
    __typename
    ... on DeletePostSuccess { id }
    ... on VoidMutationError { message }
  }
}
"""


def cancel(buffer_post_id: str) -> dict:
    data = _gql(DELETE_POST, {"input": {"id": buffer_post_id}})
    dp = data.get("deletePost") or {}
    typename = dp.get("__typename")
    ok = typename == "DeletePostSuccess"
    return {"ok": ok, "typename": typename, "error": dp.get("message") if not ok else None}
