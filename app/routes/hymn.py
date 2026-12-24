"""Hymn selection and scrolling (REST), plus helpers shared with the WebSocket."""

from typing import Optional, Tuple

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from app.services.hymn_service import hymn_service
from app.state import broadcast_to_websockets

router = APIRouter()


def select_hymn(num: str, ip: str = "unknown") -> Tuple[bool, str]:
    """Set the active hymn and broadcast it. Returns (ok, error message)."""
    ok, msg, payload = hymn_service.set_hymn(num, ip=ip)
    if ok:
        broadcast_to_websockets({"type": "hymn_update", "data": payload})
    return ok, msg


def scroll_hymn(direction: str) -> Tuple[bool, str]:
    """Queue a scroll command for the projector display and broadcast it."""
    ok, msg, payload = hymn_service.add_scroll(direction)
    if ok:
        broadcast_to_websockets({"type": "hymn_scroll", "data": payload})
    return ok, msg


def scroll_hymn_to_line(num: str, line: int, frac: float) -> Tuple[bool, str]:
    """Scroll the projector display to one line of the current hymn."""
    ok, msg, payload = hymn_service.add_line_scroll(num, line, frac)
    if ok:
        broadcast_to_websockets({"type": "hymn_scroll", "data": payload})
    return ok, msg


def broadcast_projector_position():
    broadcast_to_websockets({"type": "hymn_position", "data": hymn_service.get_position()})


async def _form_or_json_field(request: Request, value: Optional[str], field: str) -> str:
    """Accept the field as form data (control.html) or as a JSON body."""
    if value is not None:
        return value
    try:
        body = await request.json()
        return body.get(field, "") or ""
    except Exception:
        return ""


# Must be registered before the /hymn static mount.
@router.get("/hymn/displaynum.txt")
async def get_displaynum_text():
    """Compatibility route: book.html / hymn.html / lyrics-title.html poll this URL."""
    resp = PlainTextResponse(content=hymn_service.get_displaynum_text())
    resp.headers["Cache-Control"] = "no-store"
    return resp


@router.get("/api/hymns")
async def get_valid_hymns():
    """Return sorted list of available hymn numbers."""
    return hymn_service.get_valid_hymns()


@router.get("/api/history")
async def get_history():
    """Return recently selected hymn history."""
    return hymn_service.get_history()


@router.get("/api/hymn/state")
async def get_hymn_state(since: Optional[int] = None):
    """Retrieve current hymn state and scroll events since sequence number."""
    resp = JSONResponse(content=hymn_service.get_state(since=since))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@router.post("/api/hymn")
async def set_hymn(request: Request, num: Optional[str] = Form(None)):
    """Set the active hymn number and broadcast via WebSocket."""
    num = await _form_or_json_field(request, num, "num")
    client_ip = request.client.host if request.client else "unknown"
    ok, msg = select_hymn(num, ip=client_ip)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return PlainTextResponse("OK")


@router.post("/api/scroll")
async def post_scroll(request: Request, direction: Optional[str] = Form(None)):
    """Trigger a scroll command on the projection lyrics display."""
    direction = await _form_or_json_field(request, direction, "direction")
    ok, msg = scroll_hymn(direction)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return PlainTextResponse("OK")
