"""Luna MCP server — Notion, PDF, Banner tools.

FastMCP server on port 3300, exposed to the luna-bot container only.
Memory tools are NOT here — those live in the shared mcp-memory server.

Tools:
  Notion:
    create_lead_magnet(title, content, ...)
    list_lead_magnets(status=None)
    update_lead_magnet(page_id, status=None, title=None, topic=None)
  PDF:
    render_pdf(html, name, page_format='A4', landscape=False, margin_mm=None)
  Banner:
    list_templates()
    render_banner(template_name, data, name=None, width=1080, height=1350)
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from fastmcp import FastMCP

import banner as _banner
import notion as _notion
import pdf as _pdf

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
log = logging.getLogger("luna-mcp")

HOST = os.environ.get("MCP_HOST", "0.0.0.0")
PORT = int(os.environ.get("MCP_PORT", "3300"))

mcp = FastMCP("luna")


# ---- Notion ----

@mcp.tool()
def create_lead_magnet(
    title: str,
    content: str,
    topic: Optional[str] = None,
    reference: Optional[str] = None,
    reel_url: Optional[str] = None,
    status: str = "Draft",
    cover_url: Optional[str] = None,
) -> dict:
    """Create a new lead-magnet page in Notion.

    Args:
      title: Page name
      content: Markdown body (headings, lists, quotes, code, images, callouts).
               Use `> 💡 text` for blue-bg insight callouts; `> text` for brown quotes.
      topic: Optional Topic property
      reference: Optional Reference URL property
      reel_url: Optional Reel URL property
      status: Draft / Ready / Published / old
      cover_url: External URL for the page cover banner

    Returns: {page_id, url, title, blocks}.
    """
    return _notion.create_lead_magnet(
        title=title, content=content, topic=topic, reference=reference,
        reel_url=reel_url, status=status, cover_url=cover_url,
    )


@mcp.tool()
def list_lead_magnets(status: Optional[str] = None) -> list[dict]:
    """List lead-magnet pages, optionally filtered by status
    (Draft / Ready / Published / old)."""
    return _notion.list_lead_magnets(status=status)


@mcp.tool()
def update_lead_magnet(
    page_id: str,
    status: Optional[str] = None,
    title: Optional[str] = None,
    topic: Optional[str] = None,
    reference: Optional[str] = None,
) -> dict:
    """Update a lead-magnet page's properties. Pass only fields to change."""
    return _notion.update_lead_magnet(
        page_id=page_id, status=status, title=title, topic=topic, reference=reference,
    )


# ---- PDF ----

@mcp.tool()
def render_pdf(
    html: str,
    name: str,
    page_format: str = "A4",
    landscape: bool = False,
    margin_mm: Optional[list[int]] = None,
) -> dict:
    """Render a self-contained HTML document to PDF (via Chromium) and upload to Drive.

    The HTML should be a full <!doctype html>... document. Inline CSS or
    CDN-loaded fonts (Google Fonts) are fine — Chromium fetches them. Use
    `@page { size: A4; margin: 20mm 15mm; }` to fine-tune page setup;
    `break-inside: avoid` to keep sections together; `page-break-before:
    always` to force a new page.

    Args:
      html: full HTML
      name: filename for Drive (e.g. "guide-3-mistakes.pdf"). .pdf appended automatically.
      page_format: A4 / Letter / Legal / Tabloid / Ledger
      landscape: True for landscape orientation
      margin_mm: [top, right, bottom, left] in mm. Defaults to [20,15,20,15].

    Returns: {drive_url, file_id, size_bytes, name}.
    """
    return _pdf.render_pdf(
        html=html, name=name,
        page_format=page_format, landscape=landscape, margin_mm=margin_mm,
    )


# ---- Banner ----

@mcp.tool()
def list_templates() -> list[dict]:
    """List available banner templates with their data-schema docstrings.
    Call this if you're unsure which template to use or what fields to pass.
    """
    return _banner.list_templates()


@mcp.tool()
def render_banner(
    template_name: str,
    data: dict,
    name: Optional[str] = None,
    width: int = 1080,
    height: int = 1350,
) -> dict:
    """Render a banner template to PNG (via Chromium screenshot) and upload to Drive.

    Args:
      template_name: stem of a template, e.g. 'quote_card' / 'tip_list' / 'cta_card'.
                     See list_templates() for the full list + variable schemas.
      data: dict of variables matching the template's schema
      name: output filename (auto: <template>-<timestamp>.png)
      width: viewport pixels. 1080 = IG width.
      height: viewport pixels. 1350 (portrait IG, default) / 1920 (story) / 1080 (square)

    Returns: {drive_url, file_id, name}.
    """
    return _banner.render_banner(
        template_name=template_name, data=data,
        name=name, width=width, height=height,
    )


if __name__ == "__main__":
    mcp.run(transport="streamable-http", host=HOST, port=PORT)
