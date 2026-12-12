"""The gallery: every window kind with sample data, as one page for review, and headless screenshots of each."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from .samples import SAMPLES

UI = Path(__file__).with_name("ui")
VIEW = {"width": 520, "height": 760}


def open_ui(browser, on_message: Callable[[dict], None] = lambda _m: None, scale: int = 1, preview: bool = False):
    """The window's page in a (headless) browser, with the JS -> Python bridge bound to ``on_message``."""
    ctx = browser.new_context(viewport=VIEW, device_scale_factor=scale, offline=True)
    page = ctx.new_page()
    page.expose_binding("marbleGlass", lambda _source, msg: on_message(msg))
    page.goto((UI / "index.html").as_uri())
    if preview:
        page.evaluate("""() => {
            document.body.classList.add('preview');
            const stage = document.getElementById('stage'), shot = document.createElement('div');
            shot.id = 'shot'; shot.className = 'mg-desk';
            stage.before(shot); shot.append(stage);
        }""")
    return page


def gallery_html() -> str:
    """One self-contained page: each sample in its own frame, rendered by the real renderer."""
    css = "\n".join((UI / n).read_text(encoding="utf-8") for n in ("tokens.css", "bundle.css", "glass.css"))
    js = (UI / "renderer.js").read_text(encoding="utf-8")
    frames = []
    for name, state in SAMPLES.items():
        inner = (f"<!doctype html><meta charset=utf-8><style>{css}</style><body class=preview>"
                 f"<div id=shot class=mg-desk><div id=stage></div></div><script>{js}</script>"
                 f"<script>window.marble.render({json.dumps(state).replace('<', chr(92) + 'u003c')})</script>")
        frames.append((name, inner))
    cells = "".join(
        f'<figure><iframe title="{name}" scrolling="no" srcdoc="{inner.replace("&", "&amp;").replace(chr(34), "&quot;")}">'
        f"</iframe><figcaption>{name}</figcaption></figure>" for name, inner in frames)
    return ("<!doctype html><meta charset=utf-8><title>Marble Glass gallery</title><style>"
            "body{margin:0;padding:24px;background:#17110d;color:#fff;font:13px/18px 'Segoe UI',system-ui,sans-serif;"
            "display:flex;flex-wrap:wrap;gap:24px;align-items:flex-start;justify-content:center}"
            "figure{margin:0}iframe{width:500px;height:120px;border:0;border-radius:16px}"
            "figcaption{text-align:right;opacity:.55;margin-top:6px}</style>" + cells +
            "<script>addEventListener('load',()=>{for(const f of document.querySelectorAll('iframe')){"
            "const d=f.contentDocument.getElementById('shot');f.style.height=d.offsetHeight+'px';"
            "f.style.width=d.offsetWidth+'px';}})</script>")


def screenshots(browser, out: Path, scale: int = 1) -> list[Path]:
    """One PNG per window kind (on the kit's stand-in desk) plus ``gallery.png`` of them all."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    page = open_ui(browser, scale=scale, preview=True)
    try:
        for name, state in SAMPLES.items():
            page.evaluate("s => { window.marble.render(s); }", state)
            page.wait_for_timeout(250)  # the fade-in
            path = out / f"{name}.png"
            page.locator("#shot").screenshot(path=str(path))
            paths.append(path)
    finally:
        page.context.close()
    ctx = browser.new_context(viewport={"width": 1640, "height": 900}, device_scale_factor=scale, offline=True)
    try:
        page = ctx.new_page()
        html = out / "gallery.tmp.html"
        html.write_text(gallery_html(), encoding="utf-8")
        page.goto(html.resolve().as_uri())
        page.wait_for_timeout(600)
        path = out / "gallery.png"
        page.screenshot(path=str(path), full_page=True)
        paths.append(path)
        html.unlink()
    finally:
        ctx.close()
    return paths
