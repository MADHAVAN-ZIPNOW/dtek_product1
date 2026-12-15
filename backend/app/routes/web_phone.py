"""Iyampal in a browser, for iPhone and anyone without the Android app: https://<server>/m/

It serves the SAME screens as the Android app (the app's own web files), plus `webshim.js`, which answers the app's phone calls with browser features.
Calls are added by hand (a browser cannot see call recordings). Sign-in, notes, files, WhatsApp message and chat all use the same /api/app/* backend.
Only the files listed below are ever served.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response

public = APIRouter(tags=["phone-web"])

WWW = Path(os.getenv("PHONE_WWW_DIR") or Path(__file__).resolve().parents[3] / "jarvis-android" / "app" / "src" / "main" / "assets" / "www")
FILES = {
    "app.js": "text/javascript", "people.js": "text/javascript", "pro.js": "text/javascript", "orders.js": "text/javascript", "webshim.js": "text/javascript",
    "app.css": "text/css", "hero.css": "text/css", "scene.css": "text/css", "tokens.css": "text/css",
    "dtek-logo.png": "image/png", "logo-icon.png": "image/png",
}
NO_STORE = {"Cache-Control": "no-cache"}  # always the newest screens after an update

MANIFEST = {
    "name": "Iyampal", "short_name": "Iyampal", "start_url": "/m/", "scope": "/m/", "display": "standalone",
    "background_color": "#05060A", "theme_color": "#05060A", "description": "Your phone calls turned into notes, files and a WhatsApp message.",
    "icons": [{"src": "/m/dtek-logo.png", "sizes": "any", "type": "image/png", "purpose": "any"}],
}


def _index() -> str:
    page = (WWW / "index.html").read_text(encoding="utf8")
    head = (
        '<link rel="manifest" href="/m/manifest.webmanifest" />\n'
        '  <link rel="apple-touch-icon" href="/m/dtek-logo.png" />\n'
        '  <meta name="apple-mobile-web-app-capable" content="yes" />\n'
        '  <meta name="apple-mobile-web-app-title" content="Iyampal" />\n'
        '  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />\n'
    )
    page = page.replace("</head>", head + "</head>", 1)
    # the browser shim must load before app.js, and the pages' files live under /m/
    page = page.replace('<script src="app.js"></script>', '<script src="webshim.js"></script>\n  <script src="app.js"></script>', 1)
    for name in FILES:
        page = page.replace(f'"{name}"', f'"/m/{name}"')
    return page


@public.get("/m", include_in_schema=False)
async def web_redirect() -> Response:
    return Response(status_code=307, headers={"Location": "/m/"})


@public.get("/m/", response_class=HTMLResponse, include_in_schema=False)
async def web_index() -> HTMLResponse:
    if not (WWW / "index.html").is_file():
        raise HTTPException(status_code=404, detail="The web version is not installed on this server.")
    return HTMLResponse(_index(), headers=NO_STORE)


@public.get("/m/manifest.webmanifest", include_in_schema=False)
async def web_manifest() -> Response:
    return Response(json.dumps(MANIFEST), media_type="application/manifest+json", headers=NO_STORE)


@public.get("/m/{name}", include_in_schema=False)
async def web_file(name: str) -> FileResponse:
    kind = FILES.get(name)
    path = WWW / name
    if kind is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Not found.")
    return FileResponse(path, media_type=kind, headers=NO_STORE)
