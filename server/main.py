"""GuitarTracker's server: the app's files and its small API, both under
/guitar-tracker on affectionatealien.ai.

The company site forwards /guitar-tracker/* here unchanged, so the app,
its sign-in cookie and its API share one address and no cross-site
rules are needed. Run: uvicorn server.main:app --host :: --port $PORT
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from server import auth, billing, data
from server.config import PREFIX, get_settings
from server.db import engine

logging.basicConfig(level=logging.INFO)
APP_DIR = Path(__file__).resolve().parent.parent      # the repo root: index.html, sw.js, ...

@asynccontextmanager
async def lifespan(_app):
    get_settings()      # refuses to start in production without SESSION_SECRET
    engine()            # creates the tables on first run
    yield


app = FastAPI(title="GuitarTracker", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

# The app's own files; nothing else in the repo (data/, notes, netlify/) is reachable.
ROOT_FILES = {"index.html", "manifest.json", "sw.js", "icon-192.png", "icon-512.png", "favicon.ico"}
FOLDERS = ("pdfjs/", "vendor/")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".json": "application/json", ".bcmap": "application/octet-stream",
         ".txt": "text/plain; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon",
         ".wasm": "application/wasm", ".css": "text/css; charset=utf-8"}
NO_CACHE = {"index.html", "sw.js", "manifest.json"}


@app.middleware("http")
async def guard(request: Request, call_next):
    """Writes only from our own pages: a cross-site form or script cannot
    act with someone's cookie. Stripe's webhook is signed instead."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.url.path != PREFIX + "/api/billing/webhook":
        origin = request.headers.get("origin")
        s = get_settings()
        if origin and origin.lower() not in {s.origin.lower(), *s.extra_origins}:
            return JSONResponse({"detail": "Not from this site."}, status_code=403)
    response = await call_next(request)
    if request.url.path.startswith(PREFIX + "/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.get(PREFIX + "/api/health")
async def health():
    return {"ok": True}


app.include_router(auth.router)
app.include_router(billing.router)
app.include_router(data.router)


@app.get(PREFIX)
async def slash():
    return RedirectResponse(PREFIX + "/", status_code=301)


@app.get(PREFIX + "/")
async def index():
    return _file("index.html")


@app.get(PREFIX + "/{path:path}")
async def files(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "Not found"}, status_code=404)
    return _file(path)


def _file(path: str):
    ok = path in ROOT_FILES or (path.startswith(FOLDERS) and ".." not in path and "\\" not in path)
    target = (APP_DIR / path).resolve()
    if not ok or not target.is_file() or APP_DIR not in target.parents:
        return JSONResponse({"detail": "Not found"}, status_code=404)
    cache = "no-cache" if path in NO_CACHE else "public, max-age=86400"
    return FileResponse(target, media_type=TYPES.get(target.suffix.lower(), "application/octet-stream"),
                        headers={"Cache-Control": cache})


@app.get("/")
async def root():
    return RedirectResponse(PREFIX + "/", status_code=302)
