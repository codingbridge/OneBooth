"""PowerPoint and window actions on the booth PC (REST), shared with the WebSocket."""

import asyncio
from typing import Callable, Dict, Optional, Tuple

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

from app.config import BASE_DIR, WEB_PORT
from app.services.ppt_service import PPT_COM_METHODS, ppt_service
from app.state import broadcast_to_websockets

router = APIRouter()

# Action name -> blocking call returning (message, HTTP status code).
# Lambdas look up ppt_service methods at call time.
PPT_ACTIONS: Dict[str, Callable[[], Tuple[str, int]]] = {
    "download_ppt": lambda: ppt_service.download_ppt(str(BASE_DIR)),
    "display_hymn": lambda: ppt_service.display_hymn(WEB_PORT),
    "goto_ppt": lambda: ppt_service.goto_ppt(),
    "toggle_ppt_hymn": lambda: ppt_service.toggle_ppt_hymn(WEB_PORT),
    "toggle_display": lambda: ppt_service.toggle_ppt_hymn(WEB_PORT),
    "kill_tasks": lambda: ppt_service.kill_tasks(),
    **{name: (lambda n=name: ppt_service.ppt_navigate(n)) for name in PPT_COM_METHODS},
}


async def run_ppt_action(name: str) -> Optional[Tuple[str, int]]:
    """
    Run a PPT/window action off the event loop and broadcast its result.
    Returns (message, status code), or None for an unknown action.
    """
    action = PPT_ACTIONS.get(name)
    if action is None:
        return None
    msg, code = await asyncio.to_thread(action)
    broadcast_to_websockets({
        "type": "ppt_status",
        "data": {"command": name, "message": msg, "code": code, "showing": ppt_service.showing},
    })
    return msg, code


@router.post("/action/{action_name}")
@router.post("/api/action/{action_name}")
async def handle_ppt_action(action_name: str):
    """Execute PPT or window management actions."""
    result = await run_ppt_action(action_name)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Unknown action: {action_name}")
    msg, code = result
    return PlainTextResponse(content=msg, status_code=code)
