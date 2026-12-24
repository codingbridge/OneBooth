"""Behringer XR12 mixer REST routes."""

from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from app.config import save_device_config
from app.models import (
    ChannelState,
    ChannelUpdate,
    ConnectRequest,
    MainState,
    MainUpdate,
    MixerFullState,
    MixerStatus,
)
from app.services.hymn_service import hymn_service
from app.state import xr12

router = APIRouter()


@router.get("/api/state")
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


@router.get("/api/mixer/state", response_model=MixerFullState)
async def get_full_mixer_state():
    """Retrieve full mixer state (channels 1-6, main LR, connection status)."""
    return xr12.get_full_state()


@router.get("/api/status", response_model=MixerStatus)
async def get_status():
    """Retrieve current mixer connection status."""
    return xr12.get_status()


@router.post("/api/connect")
async def connect_mixer(req: ConnectRequest):
    """Change target mixer IP/port or toggle Virtual Mock mode."""
    xr12.reconfigure(ip=req.ip, port=req.port, mock_mode=req.mock_mode)
    save_device_config("xr12", req.ip, req.port, req.mock_mode)
    return {"message": "Reconnecting to mixer", "config": req.model_dump()}


@router.post("/api/sync")
async def sync_state():
    """Trigger a full state query from the physical mixer."""
    await xr12.query_all_mixer_state()
    return {"message": "Sync queries sent to mixer"}


@router.post("/api/channel/{channel_id}", response_model=ChannelState)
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


@router.post("/api/channel/{channel_id}/fader", response_model=ChannelState)
async def set_channel_fader(channel_id: int, value: float):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    return xr12.set_channel_fader(channel_id, value)


@router.post("/api/channel/{channel_id}/gain", response_model=ChannelState)
async def set_channel_gain(channel_id: int, value: float):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    return xr12.set_channel_gain(channel_id, value)


@router.post("/api/channel/{channel_id}/phantom", response_model=ChannelState)
async def set_channel_phantom(channel_id: int, phantom: bool):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    return xr12.set_channel_phantom(channel_id, phantom)


@router.post("/api/channel/{channel_id}/toggle-phantom", response_model=ChannelState)
async def toggle_channel_phantom(channel_id: int):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    current_phantom = xr12.channels[channel_id].phantom
    return xr12.set_channel_phantom(channel_id, not current_phantom)


@router.post("/api/channel/{channel_id}/mute", response_model=ChannelState)
async def set_channel_mute(channel_id: int, mute: bool):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    return xr12.set_channel_mute(channel_id, mute)


@router.post("/api/channel/{channel_id}/toggle-mute", response_model=ChannelState)
async def toggle_channel_mute(channel_id: int):
    if channel_id < 1 or channel_id > xr12.num_channels:
        raise HTTPException(status_code=400, detail="Channel out of range")
    current_mute = xr12.channels[channel_id].mute
    return xr12.set_channel_mute(channel_id, not current_mute)


@router.post("/api/main", response_model=MainState)
async def update_main(update: MainUpdate):
    if update.mute is not None:
        xr12.set_main_mute(update.mute)
    if update.db is not None:
        xr12.set_main_db(update.db)
    elif update.fader is not None:
        xr12.set_main_fader(update.fader)
    return xr12.main


@router.post("/api/main/fader", response_model=MainState)
async def set_main_fader(value: float):
    return xr12.set_main_fader(value)


@router.post("/api/main/mute", response_model=MainState)
async def set_main_mute(mute: bool):
    return xr12.set_main_mute(mute)


@router.post("/api/main/toggle-mute", response_model=MainState)
async def toggle_main_mute():
    current = xr12.main.mute
    return xr12.set_main_mute(not current)


@router.post("/api/mutes/mute-all-mics")
async def mute_all_mics():
    xr12.mute_all_mics(True)
    return {"message": "All mic channels muted"}


@router.post("/api/mutes/unmute-all-mics")
async def unmute_all_mics():
    xr12.mute_all_mics(False)
    return {"message": "All mic channels unmuted"}
