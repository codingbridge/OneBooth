import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional, Set
from urllib.parse import parse_qs, quote

from fastapi import (
    FastAPI,
    Form,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
)
from fastapi.staticfiles import StaticFiles

from app import auth
from app.config import (
    APP_CONFIG,
    BASE_DIR,
    BUNDLE_DIR,
    GOSTREAM_IP,
    GOSTREAM_MOCK,
    GOSTREAM_PORT,
    LYRICS_DIR,
    NEWHYMN_DIR,
    NUM_CHANNELS,
    WEB_HOST,
    WEB_PORT,
    XR12_IP,
    XR12_MOCK,
    XR12_PORT,
    save_device_config,
)
from app.models import (
    ChannelState,
    ChannelUpdate,
    ConnectRequest,
    HymnScrollRequest,
    HymnSetRequest,
    MainState,
    MainUpdate,
    MixerFullState,
    MixerStatus,
)
from app.services.hymn_service import hymn_service
from app.services.ppt_service import PPT_COM_METHODS, ppt_service
from app.devices.xr12 import XR12Client
from app.devices.gostream import OseeGoStreamClient

logger = logging.getLogger("AudioControl")
logging.basicConfig(level=logging.INFO)

# Global XR12 client instance
xr12: XR12Client = XR12Client(
    ip=XR12_IP,
    port=XR12_PORT,
    num_channels=NUM_CHANNELS,
    mock_mode=XR12_MOCK,
)

# Global Osee GoStream client instance
gostream: OseeGoStreamClient = OseeGoStreamClient(
    ip=GOSTREAM_IP,
    port=GOSTREAM_PORT,
    mock_mode=GOSTREAM_MOCK,
)

# Active WebSocket client queues
client_queues: Set[asyncio.Queue] = set()


def broadcast_to_websockets(message: dict):
    """Broadcast an event payload to all connected WebSocket clients."""
    if not client_queues:
        return
    text_data = json.dumps(message)
    for q in list(client_queues):
        try:
            q.put_nowait(text_data)
        except Exception:
            pass


def _on_gostream_event(payload: dict):
    broadcast_to_websockets({
        "type": "gostream_state",
        "data": payload.get("state", {}),
    })
    broadcast_to_websockets({
        "type": "gostream_event",
        "event": payload.get("type", "state_update"),
        "data": payload,
    })
    cmd_id = str(payload.get("command", {}).get("id", "")).lower()
    if cmd_id in ("pgmindex", "pgm", "program") and gostream.state.pgm in (1, 2):
        target_pip = 2 if gostream.state.pgm == 1 else 1
        if gostream.state.pip_source != target_pip and (gostream.state.connected or gostream.mock_mode):
            try:
                asyncio.get_running_loop().create_task(gostream.set_pip_source(target_pip))
            except RuntimeError:
                pass


async def _sync_pip_source_to_pgm():
    """Ensure PiP overlay source uses the opposite camera (CAM1 PGM -> CAM2 PiP, CAM2 PGM -> CAM1 PiP)."""
    if gostream.state.pgm in (1, 2):
        target_pip = 2 if gostream.state.pgm == 1 else 1
        if gostream.state.pip_source != target_pip:
            await gostream.set_pip_source(target_pip)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: register broadcast hooks & start transports
    xr12.add_listener(broadcast_to_websockets)
    await xr12.start()

    gostream.add_listener(_on_gostream_event)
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
    description="Unified Web Console for Behringer XR12 Mixer, PowerPoint & Hymnary Presentation",
    version="2.0.0",
    lifespan=lifespan,
)

# All pages are served from this app, so cross-origin access is limited to
# read-only GETs (e.g. lyrics/state polled from an OBS browser source).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET"],
)

STATIC_DIR = BUNDLE_DIR / "app" / "static"
TEMPLATES_DIR = BUNDLE_DIR / "app" / "templates"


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


# --- PIN Login ---

@app.get("/login", response_class=HTMLResponse)
async def get_login(next: str = "/"):
    return HTMLResponse(auth.login_page(auth.safe_next(next)))


@app.post("/login")
async def post_login(request: Request):
    form = parse_qs((await request.body()).decode("utf-8", "replace"))
    pin = (form.get("pin") or [""])[0]
    next_path = auth.safe_next((form.get("next") or ["/"])[0])
    ip = request.client.host if request.client else "unknown"

    if not auth.origin_allowed(request):
        return HTMLResponse(auth.login_page(next_path, "Cross-origin login refused"), status_code=403)
    wait = auth.lockout_remaining(ip)
    if wait:
        return HTMLResponse(
            auth.login_page(next_path, f"尝试次数过多，请 {wait} 秒后再试 / Too many attempts, wait {wait}s"),
            status_code=429,
        )
    if not auth.check_pin(ip, pin):
        logger.warning(f"Failed PIN login from {ip}")
        return HTMLResponse(auth.login_page(next_path, "PIN 错误 / Wrong PIN"), status_code=401)

    resp = RedirectResponse(next_path, status_code=303)
    resp.set_cookie(
        auth.COOKIE_NAME,
        auth.session_token(),
        max_age=auth.COOKIE_MAX_AGE,
        httponly=True,
        samesite="strict",
    )
    return resp


# --- Special / Legacy Hymn Routes (must precede static mounts) ---

@app.get("/hymn/displaynum.txt")
async def get_displaynum_text():
    """Compatibility route: book.html / hymn.html / lyrics-title.html poll this URL."""
    num = hymn_service.get_displaynum_text()
    resp = PlainTextResponse(content=num)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/hymn/")
@app.get("/hymn/main.html")
async def get_hymn_index():
    main_html = NEWHYMN_DIR / "main.html"
    if main_html.exists():
        return FileResponse(str(main_html))
    return HTMLResponse("<h1>Hymn main page not found</h1>", status_code=404)


# Mount static assets
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

if NEWHYMN_DIR.exists():
    app.mount("/hymn", StaticFiles(directory=str(NEWHYMN_DIR)), name="hymn")

try:
    LYRICS_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass

if LYRICS_DIR.exists():
    app.mount("/lyrics", StaticFiles(directory=str(LYRICS_DIR)), name="lyrics")


# --- UI Main Route ---

@app.get("/", response_class=HTMLResponse)
async def get_index():
    index_file = TEMPLATES_DIR / "index.html"
    if index_file.exists():
        return HTMLResponse(content=index_file.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>TCAT Audio & Media Control App Loading...</h1>")


# --- Hymn Endpoints ---

@app.get("/api/hymns")
async def get_valid_hymns():
    """Return sorted list of available hymn numbers."""
    return hymn_service.get_valid_hymns()


@app.get("/api/history")
async def get_history():
    """Return recently selected hymn history."""
    return hymn_service.get_history()


@app.get("/api/hymn/state")
async def get_hymn_state(since: Optional[int] = None):
    """Retrieve current hymn state and scroll events since sequence number."""
    resp = JSONResponse(content=hymn_service.get_state(since=since))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.post("/api/hymn")
async def set_hymn(
    request: Request,
    num: Optional[str] = Form(None),
):
    """Set the active hymn number and broadcast via WebSocket."""
    if num is None:
        try:
            body = await request.json()
            num = body.get("num", "")
        except Exception:
            num = ""

    client_ip = request.client.host if request.client else "unknown"
    ok, msg, payload = hymn_service.set_hymn(num or "", ip=client_ip)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)

    # Real-time WebSocket broadcast
    broadcast_to_websockets({
        "type": "hymn_update",
        "data": payload,
    })
    return PlainTextResponse("OK")


@app.post("/api/scroll")
async def post_scroll(
    request: Request,
    direction: Optional[str] = Form(None),
):
    """Trigger a scroll command on the projection lyrics display."""
    if direction is None:
        try:
            body = await request.json()
            direction = body.get("direction", "")
        except Exception:
            direction = ""

    ok, msg, payload = hymn_service.add_scroll(direction or "")
    if not ok:
        raise HTTPException(status_code=400, detail=msg)

    # Real-time WebSocket broadcast
    broadcast_to_websockets({
        "type": "hymn_scroll",
        "data": payload,
    })
    return PlainTextResponse("OK")


# --- PPT / Presentation Action Endpoints ---

@app.post("/action/{action_name}")
@app.post("/api/action/{action_name}")
async def handle_ppt_action(action_name: str):
    """Execute PPT or window management actions."""
    if action_name == "download_ppt":
        msg, code = await asyncio.to_thread(ppt_service.download_ppt, str(BASE_DIR))
        broadcast_to_websockets({
            "type": "ppt_status",
            "data": {"command": action_name, "message": msg, "code": code},
        })
        return PlainTextResponse(content=msg, status_code=code)

    elif action_name == "display_hymn":
        msg, code = await asyncio.to_thread(ppt_service.display_hymn, WEB_PORT)
        broadcast_to_websockets({
            "type": "ppt_status",
            "data": {"command": action_name, "message": msg, "code": code},
        })
        return PlainTextResponse(content=msg, status_code=code)

    elif action_name == "goto_ppt":
        msg, code = await asyncio.to_thread(ppt_service.goto_ppt)
        broadcast_to_websockets({
            "type": "ppt_status",
            "data": {"command": action_name, "message": msg, "code": code},
        })
        return PlainTextResponse(content=msg, status_code=code)

    elif action_name in ("toggle_ppt_hymn", "toggle_display"):
        msg, code = await asyncio.to_thread(ppt_service.toggle_ppt_hymn, WEB_PORT)
        broadcast_to_websockets({
            "type": "ppt_status",
            "data": {"command": action_name, "message": msg, "code": code},
        })
        return PlainTextResponse(content=msg, status_code=code)

    elif action_name in PPT_COM_METHODS:
        msg, code = await asyncio.to_thread(ppt_service.ppt_navigate, action_name)
        broadcast_to_websockets({
            "type": "ppt_status",
            "data": {"command": action_name, "message": msg, "code": code},
        })
        return PlainTextResponse(content=msg, status_code=code)

    elif action_name == "kill_tasks":
        msg, code = await asyncio.to_thread(ppt_service.kill_tasks)
        broadcast_to_websockets({
            "type": "ppt_status",
            "data": {"command": action_name, "message": msg, "code": code},
        })
        return PlainTextResponse(content=msg, status_code=code)

    raise HTTPException(status_code=404, detail=f"Unknown action: {action_name}")


# --- XR12 Audio Endpoints ---

@app.get("/api/state")
async def get_state_router(since: Optional[int] = None):
    """
    Polymorphic endpoint:
    - If `since` is supplied (from legacy hymn display polling), return Hymn state.
    - Otherwise, return full XR12 Mixer state.
    """
    if since is not None:
        resp = JSONResponse(content=hymn_service.get_state(since=since))
        resp.headers["Cache-Control"] = "no-store"
        return resp
    return xr12.get_full_state()


@app.get("/api/mixer/state", response_model=MixerFullState)
async def get_full_mixer_state():
    """Retrieve full mixer state (channels 1-6, main LR, connection status)."""
    return xr12.get_full_state()


@app.get("/api/status", response_model=MixerStatus)
async def get_status():
    """Retrieve current mixer connection status."""
    return xr12.get_status()


@app.post("/api/connect")
async def connect_mixer(req: ConnectRequest):
    """Change target mixer IP/port or toggle Virtual Mock mode."""
    xr12.reconfigure(ip=req.ip, port=req.port, mock_mode=req.mock_mode)
    save_device_config("xr12", req.ip, req.port, req.mock_mode)
    return {"message": "Reconnecting to mixer", "config": req.model_dump()}


@app.post("/api/sync")
async def sync_state():
    """Trigger a full state query from the physical mixer."""
    await xr12.query_all_mixer_state()
    return {"message": "Sync queries sent to mixer"}


@app.post("/api/channel/{channel_id}", response_model=ChannelState)
async def update_channel(channel_id: int, update: ChannelUpdate):
    """Update channel parameters (fader, db, gain, mute, name)."""
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail=f"Channel {channel_id} out of range (1-6)")

    if update.name is not None:
        xr12.set_channel_name(channel_id, update.name)
    if update.gain is not None:
        xr12.set_channel_gain(channel_id, update.gain)
    if update.phantom is not None:
        xr12.set_channel_phantom(channel_id, update.phantom)
    if update.mute is not None:
        xr12.set_channel_mute(channel_id, update.mute)
    if update.db is not None:
        xr12.set_channel_db(channel_id, update.db)
    elif update.fader is not None:
        xr12.set_channel_fader(channel_id, update.fader)

    return xr12.channels[channel_id]


@app.post("/api/channel/{channel_id}/fader", response_model=ChannelState)
async def set_channel_fader(channel_id: int, value: float):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    return xr12.set_channel_fader(channel_id, value)


@app.post("/api/channel/{channel_id}/gain", response_model=ChannelState)
async def set_channel_gain(channel_id: int, value: float):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    return xr12.set_channel_gain(channel_id, value)


@app.post("/api/channel/{channel_id}/phantom", response_model=ChannelState)
async def set_channel_phantom(channel_id: int, phantom: bool):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    return xr12.set_channel_phantom(channel_id, phantom)


@app.post("/api/channel/{channel_id}/toggle-phantom", response_model=ChannelState)
async def toggle_channel_phantom(channel_id: int):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    current_phantom = xr12.channels[channel_id].phantom
    return xr12.set_channel_phantom(channel_id, not current_phantom)


@app.post("/api/channel/{channel_id}/mute", response_model=ChannelState)
async def set_channel_mute(channel_id: int, mute: bool):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    return xr12.set_channel_mute(channel_id, mute)


@app.post("/api/channel/{channel_id}/toggle-mute", response_model=ChannelState)
async def toggle_channel_mute(channel_id: int):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    current_mute = xr12.channels[channel_id].mute
    return xr12.set_channel_mute(channel_id, not current_mute)


@app.post("/api/main", response_model=MainState)
async def update_main(update: MainUpdate):
    if update.mute is not None:
        xr12.set_main_mute(update.mute)
    if update.db is not None:
        xr12.set_main_db(update.db)
    elif update.fader is not None:
        xr12.set_main_fader(update.fader)
    return xr12.main


@app.post("/api/main/fader", response_model=MainState)
async def set_main_fader(value: float):
    return xr12.set_main_fader(value)


@app.post("/api/main/mute", response_model=MainState)
async def set_main_mute(mute: bool):
    return xr12.set_main_mute(mute)


@app.post("/api/main/toggle-mute", response_model=MainState)
async def toggle_main_mute():
    current = xr12.main.mute
    return xr12.set_main_mute(not current)


@app.post("/api/mutes/mute-all-mics")
async def mute_all_mics():
    xr12.mute_all_mics(True)
    return {"message": "All mic channels muted"}


@app.post("/api/mutes/unmute-all-mics")
async def unmute_all_mics():
    xr12.mute_all_mics(False)
    return {"message": "All mic channels unmuted"}


# --- Osee GoStream Video Switcher Endpoints ---

@app.get("/api/gostream/status")
async def get_gostream_status():
    """Get full state of the Osee GoStream switcher."""
    return gostream.state.to_dict()


@app.post("/api/gostream/pgm/{source}")
async def set_gostream_pgm(source: str):
    """Switch Program (PGM) bus."""
    ok = await gostream.set_pgm(source)
    if ok:
        await _sync_pip_source_to_pgm()
    return {"status": "ok" if ok else "error", "pgm": gostream.state.pgm}


@app.post("/api/gostream/pvw/{source}")
async def set_gostream_pvw(source: str):
    """Switch Preview (PVW) bus."""
    ok = await gostream.set_pvw(source)
    return {"status": "ok" if ok else "error", "pvw": gostream.state.pvw}


@app.post("/api/gostream/cut")
async def execute_gostream_cut():
    """Execute immediate CUT transition."""
    ok = await gostream.cut()
    if ok:
        await _sync_pip_source_to_pgm()
    return {"status": "ok" if ok else "error", "pgm": gostream.state.pgm, "pvw": gostream.state.pvw}


@app.post("/api/gostream/auto")
async def execute_gostream_auto():
    """Execute automated AUTO transition."""
    ok = await gostream.auto()
    if ok:
        await _sync_pip_source_to_pgm()
    return {"status": "ok" if ok else "error", "pgm": gostream.state.pgm, "pvw": gostream.state.pvw}


@app.post("/api/gostream/ftb")
async def toggle_gostream_ftb():
    """Toggle Fade to Black (FTB)."""
    ok = await gostream.ftb()
    return {"status": "ok" if ok else "error", "ftb": gostream.state.ftb_active}


@app.post("/api/gostream/stream/start")
async def start_gostream_stream():
    """Start hardware live stream."""
    ok = await gostream.start_streaming()
    return {"status": "ok" if ok else "error", "streaming": gostream.state.streaming}


@app.post("/api/gostream/stream/stop")
async def stop_gostream_stream():
    """Stop hardware live stream."""
    ok = await gostream.stop_streaming()
    return {"status": "ok" if ok else "error", "streaming": gostream.state.streaming}


@app.post("/api/gostream/stream/toggle")
async def toggle_gostream_stream():
    """Toggle live stream."""
    ok = await gostream.toggle_streaming()
    return {"status": "ok" if ok else "error", "streaming": gostream.state.streaming}


@app.post("/api/gostream/pip/toggle")
async def toggle_gostream_pip():
    """Toggle Picture-in-Picture."""
    ok = await gostream.toggle_pip()
    if ok:
        await _sync_pip_source_to_pgm()
    return {"status": "ok" if ok else "error", "pip_enabled": gostream.state.pip_enabled}


@app.post("/api/gostream/pip/source/{source}")
async def set_gostream_pip_source(source: str):
    """Set PiP video input source."""
    ok = await gostream.set_pip_source(source)
    return {"status": "ok" if ok else "error", "pip_source": gostream.state.pip_source}


@app.post("/api/gostream/pip/position/{position}")
async def set_gostream_pip_pos(position: str):
    """Set PiP layout position (top_left, top_right, bottom_left, bottom_right)."""
    ok = await gostream.set_pip_position(position)
    return {"status": "ok" if ok else "error", "pip_position": gostream.state.pip_position}


@app.post("/api/gostream/pip/size/{size}")
async def set_gostream_pip_size(size: str):
    """Set PiP scale size (small, medium, large)."""
    ok = await gostream.set_pip_size(size)
    return {"status": "ok" if ok else "error", "pip_size": gostream.state.pip_size}


@app.post("/api/gostream/settings")
async def update_gostream_settings(request: Request):
    """Update GoStream IP, Port, or Mock Mode."""
    data = await request.json()
    ip = str(data.get("ip", gostream.ip))
    port = int(data.get("port", gostream.port))
    mock = bool(data.get("mock_mode", gostream.mock_mode))
    await gostream.update_settings(ip=ip, port=port, mock_mode=mock)
    save_device_config("gostream", ip, port, mock)
    return {"status": "ok", "state": gostream.state.to_dict()}


# --- WebSocket for Real-Time 2-Way Sync (Mixer + Hymn + PPT + GoStream) ---

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    # Anyone on the page's own origin may listen (the projector display does);
    # only a PIN session may send commands.
    if not auth.origin_allowed(websocket):
        await websocket.close(code=1008)
        return
    authed = auth.is_authenticated(websocket)
    await websocket.accept()
    q: asyncio.Queue = asyncio.Queue()
    client_queues.add(q)

    async def sender_task():
        try:
            while True:
                msg = await q.get()
                await websocket.send_text(msg)
                q.task_done()
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    sender = asyncio.create_task(sender_task())

    # Send initial snapshot: Mixer state, Hymn state, and GoStream state
    initial_mixer = {
        "type": "full_state",
        "data": xr12.get_full_state().model_dump(),
    }
    initial_hymn = {
        "type": "hymn_state",
        "data": hymn_service.get_state(),
    }
    initial_gostream = {
        "type": "gostream_state",
        "data": gostream.state.to_dict(),
    }
    q.put_nowait(json.dumps(initial_mixer))
    q.put_nowait(json.dumps(initial_hymn))
    q.put_nowait(json.dumps(initial_gostream))

    try:
        while True:
            text = await websocket.receive_text()
            try:
                data = json.loads(text)
                action = data.get("action")

                if not authed and action != "ping":
                    q.put_nowait(json.dumps({"type": "auth_required"}))
                    continue

                # --- Audio Actions ---
                if action == "set_channel_fader":
                    ch = int(data["channel"])
                    val = float(data["value"])
                    xr12.set_channel_fader(ch, val)

                elif action == "set_channel_gain":
                    ch = int(data["channel"])
                    val = float(data["value"])
                    xr12.set_channel_gain(ch, val)

                elif action == "set_channel_phantom":
                    ch = int(data["channel"])
                    phantom = bool(data["phantom"])
                    xr12.set_channel_phantom(ch, phantom)

                elif action == "set_channel_mute":
                    ch = int(data["channel"])
                    mute = bool(data["mute"])
                    xr12.set_channel_mute(ch, mute)

                elif action == "set_channel_name":
                    ch = int(data["channel"])
                    name = str(data["name"])
                    xr12.set_channel_name(ch, name)

                elif action == "set_main_fader":
                    val = float(data["value"])
                    xr12.set_main_fader(val)

                elif action == "set_main_mute":
                    mute = bool(data["mute"])
                    xr12.set_main_mute(mute)

                elif action == "mute_all_mics":
                    mute = bool(data.get("mute", True))
                    xr12.mute_all_mics(mute)

                elif action == "reconnect":
                    new_ip = data.get("ip", xr12.ip)
                    new_port = int(data.get("port", xr12.port))
                    new_mock = bool(data.get("mock_mode", False))
                    xr12.reconfigure(ip=new_ip, port=new_port, mock_mode=new_mock)
                    save_device_config("xr12", new_ip, new_port, new_mock)

                # --- Hymn Actions ---
                elif action == "set_hymn":
                    num = str(data.get("num", ""))
                    ok, msg, payload = hymn_service.set_hymn(num)
                    if ok:
                        broadcast_to_websockets({
                            "type": "hymn_update",
                            "data": payload,
                        })
                    else:
                        q.put_nowait(json.dumps({"type": "hymn_error", "data": {"num": num, "message": msg}}))

                elif action == "scroll_hymn":
                    direction = str(data.get("direction", ""))
                    ok, msg, payload = hymn_service.add_scroll(direction)
                    if ok:
                        broadcast_to_websockets({
                            "type": "hymn_scroll",
                            "data": payload,
                        })

                # --- PPT Actions ---
                elif action == "ppt_action":
                    cmd = data.get("command")
                    if cmd == "download_ppt":
                        msg, code = await asyncio.to_thread(ppt_service.download_ppt, str(BASE_DIR))
                    elif cmd == "display_hymn":
                        msg, code = await asyncio.to_thread(ppt_service.display_hymn, WEB_PORT)
                    elif cmd == "goto_ppt":
                        msg, code = await asyncio.to_thread(ppt_service.goto_ppt)
                    elif cmd in ("toggle_ppt_hymn", "toggle_display"):
                        msg, code = await asyncio.to_thread(ppt_service.toggle_ppt_hymn, WEB_PORT)
                    elif cmd in PPT_COM_METHODS:
                        msg, code = await asyncio.to_thread(ppt_service.ppt_navigate, cmd)
                    elif cmd == "kill_tasks":
                        msg, code = await asyncio.to_thread(ppt_service.kill_tasks)
                    else:
                        msg, code = "Unknown PPT action", 400

                    broadcast_to_websockets({
                        "type": "ppt_status",
                        "data": {"command": cmd, "message": msg, "code": code},
                    })

                # --- GoStream Video Switcher Actions ---
                elif action == "gostream_set_pgm":
                    ok = await gostream.set_pgm(data.get("source", 1))
                    if ok:
                        await _sync_pip_source_to_pgm()
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})
                    if not ok:
                        q.put_nowait(json.dumps({"type": "gostream_event", "event": "error", "data": {"message": f"GoStream offline ({gostream.ip})"}}))

                elif action == "gostream_set_pvw":
                    ok = await gostream.set_pvw(data.get("source", 2))
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})
                    if not ok:
                        q.put_nowait(json.dumps({"type": "gostream_event", "event": "error", "data": {"message": f"GoStream offline ({gostream.ip})"}}))

                elif action == "gostream_cut":
                    ok = await gostream.cut()
                    if ok:
                        await _sync_pip_source_to_pgm()
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})
                    if not ok:
                        q.put_nowait(json.dumps({"type": "gostream_event", "event": "error", "data": {"message": f"GoStream offline ({gostream.ip})"}}))

                elif action == "gostream_auto":
                    ok = await gostream.auto()
                    if ok:
                        await _sync_pip_source_to_pgm()
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})

                elif action == "gostream_ftb":
                    await gostream.ftb()
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})

                elif action == "gostream_toggle_stream":
                    await gostream.toggle_streaming()
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})

                elif action == "gostream_start_stream":
                    await gostream.start_streaming()
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})

                elif action == "gostream_stop_stream":
                    await gostream.stop_streaming()
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})

                elif action == "gostream_toggle_pip":
                    ok = await gostream.toggle_pip()
                    if ok:
                        await _sync_pip_source_to_pgm()
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})
                    if not ok:
                        q.put_nowait(json.dumps({"type": "gostream_event", "event": "error", "data": {"message": f"GoStream offline ({gostream.ip})"}}))

                elif action == "gostream_set_pip_source":
                    await gostream.set_pip_source(data.get("source", 2))
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})

                elif action == "gostream_set_pip_pos":
                    await gostream.set_pip_position(data.get("pos", "bottom_right"))
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})

                elif action == "gostream_set_pip_size":
                    await gostream.set_pip_size(data.get("size", "small"))
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})

                elif action == "gostream_settings":
                    new_ip = data.get("ip", gostream.ip)
                    new_port = int(data.get("port", gostream.port))
                    new_mock = bool(data.get("mock_mode", gostream.mock_mode))
                    await gostream.update_settings(ip=new_ip, port=new_port, mock_mode=new_mock)
                    save_device_config("gostream", new_ip, new_port, new_mock)
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})
                    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})

                elif action == "ping":
                    q.put_nowait(json.dumps({"type": "pong"}))

            except Exception as e:
                logger.error(f"WebSocket client command error: {e}")

    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()
        client_queues.discard(q)
