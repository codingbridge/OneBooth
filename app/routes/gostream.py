"""Osee GoStream video switcher REST routes."""

from fastapi import APIRouter, Request

from app.config import save_device_config
from app.state import gostream, sync_pip_source_to_pgm

router = APIRouter()


@router.get("/api/gostream/status")
async def get_gostream_status():
    """Get full state of the Osee GoStream switcher."""
    return gostream.state.to_dict()


@router.post("/api/gostream/pgm/{source}")
async def set_gostream_pgm(source: str):
    """Switch Program (PGM) bus."""
    ok = await gostream.set_pgm(source)
    if ok:
        await sync_pip_source_to_pgm()
    return {"status": "ok" if ok else "error", "pgm": gostream.state.pgm}


@router.post("/api/gostream/pvw/{source}")
async def set_gostream_pvw(source: str):
    """Switch Preview (PVW) bus."""
    ok = await gostream.set_pvw(source)
    return {"status": "ok" if ok else "error", "pvw": gostream.state.pvw}


@router.post("/api/gostream/cut")
async def execute_gostream_cut():
    """Execute immediate CUT transition."""
    ok = await gostream.cut()
    if ok:
        await sync_pip_source_to_pgm()
    return {"status": "ok" if ok else "error", "pgm": gostream.state.pgm, "pvw": gostream.state.pvw}


@router.post("/api/gostream/auto")
async def execute_gostream_auto():
    """Execute automated AUTO transition."""
    ok = await gostream.auto()
    if ok:
        await sync_pip_source_to_pgm()
    return {"status": "ok" if ok else "error", "pgm": gostream.state.pgm, "pvw": gostream.state.pvw}


@router.post("/api/gostream/ftb")
async def toggle_gostream_ftb():
    """Toggle Fade to Black (FTB)."""
    ok = await gostream.ftb()
    return {"status": "ok" if ok else "error", "ftb": gostream.state.ftb_active}


@router.post("/api/gostream/stream/start")
async def start_gostream_stream():
    """Start hardware live stream."""
    ok = await gostream.start_streaming()
    return {"status": "ok" if ok else "error", "streaming": gostream.state.streaming}


@router.post("/api/gostream/stream/stop")
async def stop_gostream_stream():
    """Stop hardware live stream."""
    ok = await gostream.stop_streaming()
    return {"status": "ok" if ok else "error", "streaming": gostream.state.streaming}


@router.post("/api/gostream/stream/toggle")
async def toggle_gostream_stream():
    """Toggle live stream."""
    ok = await gostream.toggle_streaming()
    return {"status": "ok" if ok else "error", "streaming": gostream.state.streaming}


@router.post("/api/gostream/pip/toggle")
async def toggle_gostream_pip():
    """Toggle Picture-in-Picture."""
    ok = await gostream.toggle_pip()
    if ok:
        await sync_pip_source_to_pgm()
    return {"status": "ok" if ok else "error", "pip_enabled": gostream.state.pip_enabled}


@router.post("/api/gostream/pip/source/{source}")
async def set_gostream_pip_source(source: str):
    """Set PiP video input source."""
    ok = await gostream.set_pip_source(source)
    return {"status": "ok" if ok else "error", "pip_source": gostream.state.pip_source}


@router.post("/api/gostream/pip/position/{position}")
async def set_gostream_pip_pos(position: str):
    """Set PiP layout position (top_left, top_right, bottom_left, bottom_right)."""
    ok = await gostream.set_pip_position(position)
    return {"status": "ok" if ok else "error", "pip_position": gostream.state.pip_position}


@router.post("/api/gostream/pip/size/{size}")
async def set_gostream_pip_size(size: str):
    """Set PiP scale size (small, medium, large)."""
    ok = await gostream.set_pip_size(size)
    return {"status": "ok" if ok else "error", "pip_size": gostream.state.pip_size}


@router.post("/api/gostream/settings")
async def update_gostream_settings(request: Request):
    """Update GoStream IP, Port, or Mock Mode."""
    data = await request.json()
    ip = str(data.get("ip", gostream.ip))
    port = int(data.get("port", gostream.port))
    mock = bool(data.get("mock_mode", gostream.mock_mode))
    await gostream.update_settings(ip=ip, port=port, mock_mode=mock)
    save_device_config("gostream", ip, port, mock)
    return {"status": "ok", "state": gostream.state.to_dict()}
