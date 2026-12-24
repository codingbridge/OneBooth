"""Shared runtime state: the device clients and the WebSocket broadcast list."""

import asyncio
import json
from typing import Set

from app.config import (
    GOSTREAM_IP,
    GOSTREAM_MOCK,
    GOSTREAM_PORT,
    NUM_CHANNELS,
    XR12_IP,
    XR12_MOCK,
    XR12_PORT,
)
from app.devices.gostream import OseeGoStreamClient
from app.devices.xr12 import XR12Client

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


def broadcast_gostream_state():
    broadcast_to_websockets({"type": "gostream_state", "data": gostream.state.to_dict()})


def on_gostream_event(payload: dict):
    """GoStream client listener: forward state/events and keep PiP on the other camera."""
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


async def sync_pip_source_to_pgm():
    """Ensure PiP overlay source uses the opposite camera (CAM1 PGM -> CAM2 PiP, CAM2 PGM -> CAM1 PiP)."""
    if gostream.state.pgm in (1, 2):
        target_pip = 2 if gostream.state.pgm == 1 else 1
        if gostream.state.pip_source != target_pip:
            await gostream.set_pip_source(target_pip)


# One picture change at a time, so two consoles can't interleave their commands.
_scene_lock = asyncio.Lock()


async def set_scene(camera: int, pip: bool) -> bool:
    """Put a whole picture on air: camera 1 or 2 full screen, with or without the other in a corner.

    Safe to repeat: asking for the picture that is already on air changes nothing.
    """
    if camera not in (1, 2):
        raise ValueError(f"Unknown camera {camera}")
    async with _scene_lock:
        # Remove the small picture before the cut, and add it after, so viewers
        # don't see it flash over the wrong camera.
        if not pip and not await gostream.set_pip_enable(False):
            return False
        if gostream.state.pgm != camera:
            if not await gostream.set_pvw(camera):
                return False
            await asyncio.sleep(0.06)  # let the switcher cue the camera before the cut
            if not await gostream.cut():
                return False
        await sync_pip_source_to_pgm()
        if pip:
            return await gostream.set_pip_enable(True)
        return True
