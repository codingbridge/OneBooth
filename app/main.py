"""FastAPI application: middleware, routers and static mounts."""

import logging
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import auth
from app.config import APP_CONFIG, BUNDLE_DIR, LYRICS_DIR, NEWHYMN_DIR, WEB_PORT
from app.routes import gostream as gostream_routes
from app.routes import hymn, login, mixer, pages, ppt, ws
from app.state import broadcast_to_websockets, gostream, on_gostream_event, xr12

logger = logging.getLogger("AudioControl")
logging.basicConfig(level=logging.INFO)

STATIC_DIR = BUNDLE_DIR / "app" / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: register broadcast hooks & start transports
    xr12.add_listener(broadcast_to_websockets)
    await xr12.start()

    gostream.add_listener(on_gostream_event)
    await gostream.start()

    logger.info(f"AudioControl Service initialized on port {WEB_PORT} (XR12 & GoStream).")
    logger.info(f"Console PIN: {APP_CONFIG.get('pin')} (set \"pin\" in config.json to change it)")
    yield
    # Shutdown
    await xr12.stop()
    await gostream.stop()
    logger.info("AudioControl Service stopped.")


app = FastAPI(
    title="TCAT Audio & Media Control",
    description="Unified Web Console for Behringer XR12 Mixer, Osee GoStream, PowerPoint & Hymnary Presentation",
    version="2.0.0",
    lifespan=lifespan,
)

# --- Middleware (the last one added runs first) ---

# All pages are served from this app, so cross-origin access is limited to
# read-only GETs (e.g. lyrics/state polled from an OBS browser source).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET"],
)


@app.middleware("http")
async def add_no_cache_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@app.middleware("http")
async def require_pin(request: Request, call_next):
    """Require the PIN session for control pages and every state-changing request."""
    path = request.url.path
    if path == "/login":
        return await call_next(request)
    if request.method in SAFE_METHODS:
        if path in auth.PROTECTED_PAGES and not auth.is_authenticated(request):
            return RedirectResponse(f"/login?next={quote(path)}", status_code=303)
        return await call_next(request)
    if not auth.origin_allowed(request):
        return JSONResponse({"detail": "Cross-origin request refused"}, status_code=403)
    if not auth.is_authenticated(request):
        return JSONResponse({"detail": "PIN login required"}, status_code=401)
    return await call_next(request)


# --- Routes (registered before the static mounts so /hymn/... routes win) ---

for module in (login, pages, hymn, ppt, mixer, gostream_routes, ws):
    app.include_router(module.router)


# --- Static files ---


class FreshStaticFiles(StaticFiles):
    """Static files the browser must check for a newer version every time it uses them.

    Otherwise the projector can keep an old page after an upgrade, or last week's 902.
    """

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

if NEWHYMN_DIR.exists():
    app.mount("/hymn", FreshStaticFiles(directory=str(NEWHYMN_DIR)), name="hymn")

try:
    LYRICS_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass

if LYRICS_DIR.exists():
    app.mount("/lyrics", FreshStaticFiles(directory=str(LYRICS_DIR)), name="lyrics")
