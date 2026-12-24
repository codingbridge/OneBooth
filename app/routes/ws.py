"""WebSocket for real-time two-way sync (mixer, hymn, PPT, GoStream)."""

import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app import auth
from app.config import save_device_config
from app.routes.hymn import (
    broadcast_projector_position,
    scroll_hymn,
    scroll_hymn_to_line,
    select_hymn,
)
from app.routes.ppt import run_ppt_action
from app.services.hymn_service import hymn_service
from app.services.ppt_service import ppt_service
from app.state import (
    broadcast_gostream_state,
    broadcast_to_websockets,
    client_queues,
    gostream,
    set_scene,
    sync_pip_source_to_pgm,
    xr12,
)

logger = logging.getLogger("AudioControl")
router = APIRouter()


def _handle_mixer_action(action: str, data: dict) -> bool:
    """Apply an XR12 command. Returns False if the action is not a mixer action."""
    if action == "set_channel_fader":
        xr12.set_channel_fader(int(data["channel"]), float(data["value"]))
    elif action == "set_channel_gain":
        xr12.set_channel_gain(int(data["channel"]), float(data["value"]))
    elif action == "set_channel_phantom":
        xr12.set_channel_phantom(int(data["channel"]), bool(data["phantom"]))
    elif action == "set_channel_mute":
        xr12.set_channel_mute(int(data["channel"]), bool(data["mute"]))
    elif action == "set_main_fader":
        xr12.set_main_fader(float(data["value"]))
    elif action == "set_main_mute":
        xr12.set_main_mute(bool(data["mute"]))
    elif action == "mute_all_mics":
        xr12.mute_all_mics(bool(data.get("mute", True)))
    elif action == "reconnect":
        new_ip = data.get("ip", xr12.ip)
        new_port = int(data.get("port", xr12.port))
        new_mock = bool(data.get("mock_mode", False))
        xr12.reconfigure(ip=new_ip, port=new_port, mock_mode=new_mock)
        save_device_config("xr12", new_ip, new_port, new_mock)
    else:
        return False
    return True


async def _handle_gostream_action(action: str, data: dict, reply) -> bool:
    """Apply a GoStream command. Returns False if the action is not a GoStream action."""
    # Actions whose result the operator must see: report "offline" to the caller on failure.
    report_offline = True

    if action == "gostream_set_scene":
        ok = await set_scene(int(data["camera"]), bool(data["pip"]))
    elif action == "gostream_start_stream":
        ok = await gostream.start_streaming()
    elif action == "gostream_stop_stream":
        ok = await gostream.stop_streaming()
    elif action == "gostream_set_pgm":
        ok = await gostream.set_pgm(data.get("source", 1))
        if ok:
            await sync_pip_source_to_pgm()
    elif action == "gostream_set_pvw":
        ok = await gostream.set_pvw(data.get("source", 2))
    elif action == "gostream_cut":
        ok = await gostream.cut()
        if ok:
            await sync_pip_source_to_pgm()
    elif action == "gostream_toggle_pip":
        ok = await gostream.toggle_pip()
        if ok:
            await sync_pip_source_to_pgm()
    else:
        report_offline = False
        ok = True
        if action == "gostream_auto":
            if await gostream.auto():
                await sync_pip_source_to_pgm()
        elif action == "gostream_ftb":
            await gostream.ftb()
        elif action == "gostream_toggle_stream":
            await gostream.toggle_streaming()
        elif action == "gostream_set_pip_source":
            await gostream.set_pip_source(data.get("source", 2))
        elif action == "gostream_set_pip_pos":
            await gostream.set_pip_position(data.get("pos", "bottom_right"))
        elif action == "gostream_set_pip_size":
            await gostream.set_pip_size(data.get("size", "small"))
        elif action == "gostream_settings":
            new_ip = data.get("ip", gostream.ip)
            new_port = int(data.get("port", gostream.port))
            new_mock = bool(data.get("mock_mode", gostream.mock_mode))
            await gostream.update_settings(ip=new_ip, port=new_port, mock_mode=new_mock)
            save_device_config("gostream", new_ip, new_port, new_mock)
        else:
            return False

    broadcast_gostream_state()
    if report_offline and not ok:
        reply({"type": "gostream_event", "event": "error",
               "data": {"message": "Video switcher not connected 影像切換器未連線"}})
    return True


def _is_booth_pc(websocket: WebSocket) -> bool:
    """True when the page is open on this computer, as the projector display is."""
    host = websocket.client.host if websocket.client else ""
    server = websocket.scope.get("server") or ("",)
    return host in ("127.0.0.1", "::1", "::ffff:127.0.0.1") or (bool(host) and host == server[0])


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    # Anyone on the page's own origin may listen (the projector display does);
    # only a PIN session may send commands. The display has no session, so it may
    # also report its scroll position, but only from the booth PC.
    if not auth.origin_allowed(websocket):
        await websocket.close(code=1008)
        return
    authed = auth.is_authenticated(websocket)
    await websocket.accept()
    q: asyncio.Queue = asyncio.Queue()
    client_queues.add(q)

    def reply(message: dict):
        """Send a message to this client only."""
        q.put_nowait(json.dumps(message))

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

    # Initial snapshot: mixer, hymn and GoStream state
    reply({"type": "full_state", "data": xr12.get_full_state().model_dump()})
    reply({"type": "hymn_state", "data": {
        **hymn_service.get_state(),
        "history": hymn_service.get_history(),
        "showing": ppt_service.showing,
        "position": hymn_service.get_position(),
    }})
    reply({"type": "gostream_state", "data": gostream.state.to_dict()})

    try:
        while True:
            text = await websocket.receive_text()
            try:
                data = json.loads(text)
                action = data.get("action")

                if action == "ping":
                    reply({"type": "pong"})
                    continue
                if action == "projector_position":
                    if _is_booth_pc(websocket) and hymn_service.set_position(
                        q, str(data["num"]), float(data["top"]), float(data["bottom"])
                    ):
                        broadcast_projector_position()
                    continue
                if not authed:
                    reply({"type": "auth_required"})
                    continue

                if _handle_mixer_action(action, data):
                    pass

                elif action == "set_hymn":
                    num = str(data.get("num", ""))
                    ok, msg = select_hymn(num)
                    if not ok:
                        reply({"type": "hymn_error", "data": {"num": num, "message": msg}})

                elif action == "scroll_hymn":
                    scroll_hymn(str(data.get("direction", "")))

                elif action == "scroll_hymn_to":
                    num = str(data["num"])
                    ok, msg = scroll_hymn_to_line(num, int(data["line"]), float(data.get("frac", 0)))
                    if not ok:
                        reply({"type": "hymn_scroll_error", "data": {"num": num, "message": msg}})

                elif action == "ppt_action":
                    cmd = data.get("command")
                    if await run_ppt_action(cmd) is None:
                        broadcast_to_websockets({
                            "type": "ppt_status",
                            "data": {"command": cmd, "message": "Unknown PPT action", "code": 400},
                        })

                else:
                    await _handle_gostream_action(action, data, reply)

            except Exception as e:
                logger.error(f"WebSocket client command error: {e}")

    except WebSocketDisconnect:
        pass
    finally:
        sender.cancel()
        client_queues.discard(q)
        if hymn_service.drop_position(q):
            broadcast_projector_position()
