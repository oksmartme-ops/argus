"""HTML → PDF via Playwright/Chromium, then upload to Drive."""
from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from pathlib import Path
from typing import Optional

from playwright.async_api import async_playwright

import drive as _drive_mod

log = logging.getLogger(__name__)

LUNA_DRIVE_FOLDER_ID = os.environ.get("LUNA_DRIVE_FOLDER_ID", "").strip() or None


async def _render(html: str, out_path: str,
                  page_format: str = "A4",
                  landscape: bool = False,
                  margin: Optional[dict] = None,
                  wait_until: str = "networkidle") -> None:
    margin = margin or {"top": "20mm", "right": "15mm", "bottom": "20mm", "left": "15mm"}
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(args=["--no-sandbox"])
        try:
            context = await browser.new_context()
            page = await context.new_page()
            await page.set_content(html, wait_until=wait_until)
            await page.pdf(
                path=out_path,
                format=page_format,
                landscape=landscape,
                margin=margin,
                print_background=True,
            )
        finally:
            await browser.close()


def render_pdf(html: str, name: str,
               page_format: str = "A4",
               landscape: bool = False,
               margin_mm: Optional[list[int]] = None) -> dict:
    """Render HTML to PDF and upload to Drive.

    Args:
        html: full HTML document (with inline CSS / CDN refs).
        name: filename for the Drive file (e.g. "lead-magnet-3-mistakes.pdf"). Auto-appends .pdf if missing.
        page_format: A4 / Letter / Legal / Tabloid / Ledger
        landscape: True for wide format
        margin_mm: [top, right, bottom, left] in millimetres; default 20,15,20,15

    Returns: {drive_url, file_id, size_bytes}.
    """
    if not name.lower().endswith(".pdf"):
        name = name + ".pdf"
    margin = None
    if margin_mm and len(margin_mm) == 4:
        margin = {
            "top": f"{margin_mm[0]}mm",
            "right": f"{margin_mm[1]}mm",
            "bottom": f"{margin_mm[2]}mm",
            "left": f"{margin_mm[3]}mm",
        }
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        out_path = tmp.name
    try:
        asyncio.run(_render(
            html, out_path,
            page_format=page_format,
            landscape=landscape, margin=margin,
        ))
        size = Path(out_path).stat().st_size
        f = _drive_mod.upload(
            out_path, name=name,
            folder_id=LUNA_DRIVE_FOLDER_ID,
            mime="application/pdf", public=True,
        )
        log.info("pdf: rendered %s (%d bytes) → drive %s", name, size, f["id"])
        return {
            "drive_url": f.get("webViewLink"),
            "file_id": f["id"],
            "size_bytes": size,
            "name": f["name"],
        }
    finally:
        Path(out_path).unlink(missing_ok=True)
