from typing import Any, List, Optional
from pydantic import BaseModel, Field


class ChannelUpdate(BaseModel):
    fader: Optional[float] = Field(None, ge=0.0, le=1.0, description="Fader position 0.0 to 1.0")
    db: Optional[float] = Field(None, description="Fader level in decibels (-90.0 to +10.0)")
    gain: Optional[float] = Field(None, ge=0.0, le=1.0, description="Preamp Gain 0.0 to 1.0")
    phantom: Optional[bool] = Field(None, description="True if +48V phantom power is ON")
    mute: Optional[bool] = Field(None, description="True if muted, False if active")
    name: Optional[str] = Field(None, max_length=16, description="Channel label name")


class MainUpdate(BaseModel):
    fader: Optional[float] = Field(None, ge=0.0, le=1.0, description="Fader position 0.0 to 1.0")
    db: Optional[float] = Field(None, description="Fader level in decibels (-90.0 to +10.0)")
    mute: Optional[bool] = Field(None, description="True if muted, False if active")


class ChannelState(BaseModel):
    id: int
    name: str
    fader: float = 0.0
    db: float = -90.0
    db_display: str = "-∞ dB"
    gain: float = 0.5
    gain_db: float = 24.0
    phantom: bool = False
    mute: bool = False
    color: int = 1


class MainState(BaseModel):
    name: str = "Main LR"
    fader: float = 0.75  # Unity 0.0 dB default
    db: float = 0.0
    db_display: str = "0.0 dB"
    mute: bool = False


class MixerStatus(BaseModel):
    ip: str
    port: int
    connected: bool
    mock_mode: bool
    device_name: str = "XR12"
    firmware: str = "1.18"
    last_response_time: Optional[float] = None


class MixerFullState(BaseModel):
    status: MixerStatus
    channels: List[ChannelState]
    main: MainState


class ConnectRequest(BaseModel):
    ip: str = "192.168.1.44"
    port: int = 10024
    mock_mode: bool = False


# Hymn & PPT Models
class HymnSetRequest(BaseModel):
    num: str = ""


class HymnScrollRequest(BaseModel):
    direction: str


class HymnScrollEvent(BaseModel):
    seq: int
    cmd: str


class HymnStateResponse(BaseModel):
    num: str
    seq: int
    events: List[HymnScrollEvent] = []


class PptActionResponse(BaseModel):
    message: str
    status_code: int = 200
