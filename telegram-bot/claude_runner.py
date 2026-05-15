"""Bridge between Telegram messages and claude-agent-sdk.

Minimal reusable wrapper:
  - loads CLAUDE.md as system prompt
  - configures the mcp-memory MCP server so Claude can save/recall notes
  - resumes per-chat sessions
  - streams text deltas to a callback (used to edit the Telegram reply in-place)
"""

import asyncio
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Optional

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ResultMessage,
    TextBlock,
)
from claude_agent_sdk.types import StreamEvent

log = logging.getLogger("argus.claude")

CLAUDE_MD_PATH = Path(os.environ.get("CLAUDE_MD_PATH", "/app/CLAUDE.md"))
MCP_MEMORY_URL = os.environ.get("MCP_MEMORY_URL", "http://mcp-memory:3100/mcp")
MCP_POSTING_URL = os.environ.get("MCP_POSTING_URL", "")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6")
CLAUDE_MAX_TURNS = int(os.environ.get("CLAUDE_MAX_TURNS", "20"))
CLAUDE_TIMEOUT_SECONDS = int(os.environ.get("CLAUDE_TIMEOUT_SECONDS", "300"))


def _load_system_prompt() -> str:
    if CLAUDE_MD_PATH.exists():
        return CLAUDE_MD_PATH.read_text(encoding="utf-8")
    log.warning("CLAUDE.md not found at %s — using bare default persona", CLAUDE_MD_PATH)
    return "You are Argus, an Instagram competitor intelligence agent."


def _mcp_servers() -> dict:
    servers = {
        "memory": {"type": "http", "url": MCP_MEMORY_URL},
    }
    if MCP_POSTING_URL:
        servers["posting"] = {"type": "http", "url": MCP_POSTING_URL}
    return servers


@dataclass
class RunResult:
    content: str
    session_id: Optional[str]
    interrupted: bool = False
    error: Optional[str] = None


async def run_turn(
    prompt: str,
    resume_session_id: Optional[str],
    on_text_delta: Optional[Callable[[str], Awaitable[None]]] = None,
) -> RunResult:
    """Run one chat turn against Claude. Streams text deltas to on_text_delta.

    Returns RunResult.content (final text) and the new session_id from
    ResultMessage — caller persists it for the next turn.
    """
    options = ClaudeAgentOptions(
        max_turns=CLAUDE_MAX_TURNS,
        model=CLAUDE_MODEL,
        system_prompt=_load_system_prompt(),
        mcp_servers=_mcp_servers(),
        include_partial_messages=on_text_delta is not None,
        cwd="/app",
    )
    if resume_session_id:
        options.resume = resume_session_id

    text_parts: list[str] = []
    session_id: Optional[str] = None

    async def _run() -> None:
        nonlocal session_id
        client = ClaudeSDKClient(options)
        try:
            await client.connect()
            await client.query(prompt)
            async for message in client.receive_messages():
                if isinstance(message, ResultMessage):
                    session_id = getattr(message, "session_id", None) or session_id
                    result = getattr(message, "result", None)
                    if result:
                        text_parts.append(str(result))
                    break

                # capture in-message session id (some CLI versions only set it here)
                msg_sid = getattr(message, "session_id", None)
                if msg_sid:
                    session_id = msg_sid

                # incremental text deltas → stream to caller
                if on_text_delta and isinstance(message, StreamEvent):
                    event = message.event or {}
                    if event.get("type") == "content_block_delta":
                        delta = event.get("delta", {})
                        if delta.get("type") == "text_delta":
                            chunk = delta.get("text", "")
                            if chunk:
                                await on_text_delta(chunk)

                # full assistant message → also collect for fallback
                if isinstance(message, AssistantMessage):
                    content = getattr(message, "content", []) or []
                    for block in content:
                        if isinstance(block, TextBlock):
                            text_parts.append(block.text)
        finally:
            await client.disconnect()

    try:
        await asyncio.wait_for(_run(), timeout=CLAUDE_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        return RunResult(
            content="⚠️ Claude turn timed out.",
            session_id=session_id,
            error="timeout",
        )
    except Exception as exc:
        log.exception("Claude turn failed")
        return RunResult(
            content=f"⚠️ Claude error: {exc}",
            session_id=session_id,
            error=str(exc),
        )

    # ResultMessage.result is preferred; fall back to concatenated assistant text
    # (de-dup the simple case where result text duplicates the streamed parts).
    final_text = ""
    for chunk in text_parts:
        if chunk and chunk not in final_text:
            final_text = (final_text + "\n" + chunk).strip() if final_text else chunk
    return RunResult(content=final_text or "(no response)", session_id=session_id)
