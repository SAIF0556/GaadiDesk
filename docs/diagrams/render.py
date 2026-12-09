"""Render the GaadiDesk architecture diagrams with a headless Chromium (Playwright) and Mermaid 11 from jsDelivr.

    uv run python docs/diagrams/render.py                       # everything below
    uv run python docs/diagrams/render.py architecture.mmd      # -> architecture.svg + architecture.png
    uv run python docs/diagrams/render.py approval.mmd          # -> approval.svg + approval.png
    uv run python docs/diagrams/render.py architecture-slide.html   # -> architecture-slide.png (1920x1080)

A .mmd file becomes NAME.svg (white background) and NAME.png next to it; theme and spacing come from
mermaid-config.json. An .html file is screenshotted at 1920x1080 (the element #frame). Needs network for the Mermaid
script. If the installed Playwright wants a newer Chromium than the one in the cache, the cached headless shell is
used instead (same fallback as tests/ui/test_ui_smoke.py)."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"
PAGE = """<!doctype html><html><head><meta charset="utf-8">
<style>html,body{margin:0;background:#ffffff;} #out{display:inline-block;background:#ffffff;padding:24px;}</style>
<script src="MERMAID"></script></head><body><div id="out"></div></body></html>"""
DEFAULT = ["architecture.mmd", "approval.mmd", "architecture-slide.html"]


def _browser(p):
    try:
        return p.chromium.launch()
    except Exception:  # fall back to a Chromium already in the Playwright cache
        cache = Path.home() / "Library" / "Caches" / "ms-playwright"
        if not cache.exists():
            cache = Path.home() / ".cache" / "ms-playwright"
        found = sorted(cache.glob("chromium_headless_shell-*/*/chrome-headless-shell")) or sorted(
            cache.glob("chromium_headless_shell-*/*/headless_shell"))
        if not found:
            raise
        return p.chromium.launch(executable_path=str(found[-1]))


def _white_background(svg: str) -> str:
    m = re.search(r'viewBox="([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)"', svg)
    if not m:
        return svg
    x, y, w, h = m.groups()
    i = svg.index(">", svg.index("<svg")) + 1
    return svg[:i] + f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#ffffff"/>' + svg[i:]


def render_mermaid(p, src: Path, scale: float, config: dict) -> dict:
    browser = _browser(p)
    page = browser.new_page(device_scale_factor=scale, viewport={"width": 1920, "height": 1080})
    page.set_content(PAGE.replace("MERMAID", MERMAID), wait_until="networkidle")
    page.wait_for_function("typeof window.mermaid !== 'undefined'")
    svg = page.evaluate(
        """async ([text, cfg]) => {
            mermaid.initialize(Object.assign({startOnLoad: false, securityLevel: 'strict'}, cfg));
            const {svg} = await mermaid.render('gd', text);
            return svg;
        }""",
        [src.read_text(encoding="utf-8"), config],
    )
    svg = _white_background(svg)
    src.with_suffix(".svg").write_text(svg, encoding="utf-8")
    page.evaluate("svg => { document.getElementById('out').innerHTML = svg; }", svg)
    out = page.locator("#out")
    box = out.bounding_box()
    out.screenshot(path=str(src.with_suffix(".png")))
    browser.close()
    return {"svg": src.with_suffix(".svg").name, "png": src.with_suffix(".png").name,
            "png_px": [round(box["width"] * scale), round(box["height"] * scale)]}


def render_html(p, src: Path, scale: float) -> dict:
    browser = _browser(p)
    page = browser.new_page(device_scale_factor=scale, viewport={"width": 1920, "height": 1080})
    page.goto(src.resolve().as_uri(), wait_until="networkidle")
    frame = page.locator("#frame")
    box = frame.bounding_box()
    frame.screenshot(path=str(src.with_suffix(".png")))
    browser.close()
    return {"png": src.with_suffix(".png").name, "png_px": [round(box["width"] * scale), round(box["height"] * scale)]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("files", nargs="*", help="files in docs/diagrams (default: all diagrams)")
    ap.add_argument("--scale", type=float, default=None, help="device scale factor (default 1 for .mmd, 1 for .html)")
    a = ap.parse_args()
    config = json.loads((HERE / "mermaid-config.json").read_text(encoding="utf-8"))
    with sync_playwright() as p:
        for name in a.files or DEFAULT:
            src = Path(name) if Path(name).is_absolute() else HERE / Path(name).name
            if src.suffix == ".mmd":
                info = render_mermaid(p, src, a.scale or 1.0, config)
            elif src.suffix == ".html":
                info = render_html(p, src, a.scale or 1.0)
            else:
                raise SystemExit(f"unsupported file: {src}")
            print(json.dumps({"src": src.name, **info}))


if __name__ == "__main__":
    main()
