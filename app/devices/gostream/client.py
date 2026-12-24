"""
Osee GoStream Deck Async TCP Client
Handles connection management, command transmission, push state tracking, and mock simulation.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Union

from .protocol import (
    CommandType,
    GoStreamCommand,
    GoStreamSource,
    PacketStreamBuffer,
    PipPosition,
    PipSize,
    encode_packet,
)

logger = logging.getLogger("OseeGoStream")


def normalize_source(source: Union[int, str, GoStreamSource]) -> int:
    """Normalize input source specification to integer 1-6."""
    if isinstance(source, GoStreamSource):
        return source.value
    if isinstance(source, int):
        return max(1, min(6, source))
    if isinstance(source, str):
        s = source.strip().lower()
        if s.startswith("in"):
            s = s[2:]
        if s.isdigit():
            return max(1, min(6, int(s)))
        if s == "aux":
            return GoStreamSource.AUX.value
        if s in ("mp", "player", "media"):
            return GoStreamSource.MP.value
    return 1


@dataclass
class SwitcherState:
    """Live state of the Osee GoStream switcher."""
    connected: bool = False
    ip: str = "192.168.1.72"
    port: int = 19010
    mock_mode: bool = False

    # View Switching (1..4 = In1..In4, 5 = AUX, 6 = MP)
    pgm: int = 1
    pvw: int = 2

    # Streaming
    streaming: bool = False
    stream_start_time: Optional[float] = None
    stream_duration_sec: int = 0

    # Picture-in-Picture (PiP)
    pip_enabled: bool = False
    pip_source: int = 2
    pip_position: str = PipPosition.BOTTOM_RIGHT.value
    pip_size: str = PipSize.SMALL.value

    # Fade to Black
    ftb_active: bool = False

    # Diagnostics
    last_event: str = "Initialized"
    recent_events: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.streaming and self.stream_start_time:
            d["stream_duration_sec"] = int(time.time() - self.stream_start_time)
        return d


class OseeGoStreamClient:
    """
    High-level asynchronous client for Osee GoStream video switchers.
    Communicates over TCP port 19010 using the GoStream Protocol (GSP).
    """

    def __init__(
        self,
        ip: str = "192.168.1.72",
        port: int = 19010,
        mock_mode: bool = False,
        reconnect_interval: float = 3.0,
    ):
        self.ip = ip
        self.port = port
        self.mock_mode = mock_mode
        self.reconnect_interval = reconnect_interval

        self.state = SwitcherState(ip=ip, port=port, mock_mode=mock_mode)
        self._listeners: List[Callable[[dict], None]] = []

        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._rx_buffer = PacketStreamBuffer()

        self._running = False
        self._rx_task: Optional[asyncio.Task] = None
        self._keepalive_task: Optional[asyncio.Task] = None
        self._stream_timer_task: Optional[asyncio.Task] = None

        # Protocol version detection (2 = firmware >= 2.3.0, 1 = firmware < 2.3.0)
        self._protocol_version: int = 2
        self._saw_v2_marker: bool = False
        self._device_model: Optional[int] = None
        self._input_sources: List[int] = []
        self._usk_key_type: Optional[str] = None
        self._pip_x: float = 11.5
        self._pip_y: float = 6.2

    def add_listener(self, callback: Callable[[dict], None]):
        """Register a callback for state changes and events."""
        if callback not in self._listeners:
            self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[dict], None]):
        """Remove a previously registered callback."""
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _notify(self, event_type: str = "state_update", extra: Optional[dict] = None):
        """Notify all listeners of a state change or packet event."""
        payload = {
            "type": event_type,
            "state": self.state.to_dict(),
            "timestamp": time.time(),
        }
        if extra:
            payload.update(extra)

        for callback in self._listeners:
            try:
                callback(payload)
            except Exception as e:
                logger.debug(f"Listener error: {e}")

    def _log_event(self, text: str, direction: str = "internal", cmd_data: Optional[dict] = None):
        """Log an event to the recent event buffer."""
        entry = {
            "time": time.strftime("%H:%M:%S"),
            "direction": direction,
            "text": text,
            "data": cmd_data,
        }
        self.state.last_event = text
        self.state.recent_events.append(entry)
        if len(self.state.recent_events) > 50:
            self.state.recent_events.pop(0)

    # -------------------------------------------------------------------------
    # Connection Lifecycle
    # -------------------------------------------------------------------------

    async def start(self):
        """Start the client connection loop."""
        if self._running:
            return
        self._running = True

        if self.mock_mode:
            logger.info("Starting Osee GoStream Client in MOCK mode.")
            self.state.connected = True
            self.state.mock_mode = True
            self._log_event("Mock switcher ready", direction="system")
            self._notify("connected")
            return

        logger.info(f"Connecting to Osee GoStream Deck at {self.ip}:{self.port}...")
        self._rx_task = asyncio.create_task(self._connection_loop())
        self._stream_timer_task = asyncio.create_task(self._stream_timer_loop())

    async def stop(self):
        """Disconnect and stop client operations."""
        self._running = False
        if self._rx_task:
            self._rx_task.cancel()
            self._rx_task = None
        if self._keepalive_task:
            self._keepalive_task.cancel()
            self._keepalive_task = None
        if self._stream_timer_task:
            self._stream_timer_task.cancel()
            self._stream_timer_task = None

        await self._close_transport()
        self.state.connected = False
        self._log_event("Disconnected", direction="system")
        self._notify("disconnected")

    async def update_settings(self, ip: str, port: int = 19010, mock_mode: Optional[bool] = None):
        """Update connection settings and reconnect if needed."""
        changed = False
        if ip != self.ip or port != self.port:
            self.ip = ip
            self.port = port
            self.state.ip = ip
            self.state.port = port
            changed = True

        if mock_mode is not None and mock_mode != self.mock_mode:
            self.mock_mode = mock_mode
            self.state.mock_mode = mock_mode
            changed = True

        if changed and self._running:
            await self.stop()
            await self.start()

    async def _close_transport(self):
        """Safely close network writer."""
        if self._writer:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass
            self._writer = None
            self._reader = None

    async def _connection_loop(self):
        """Continuous connection maintainer with auto-reconnect."""
        while self._running:
            try:
                self._reader, self._writer = await asyncio.wait_for(
                    asyncio.open_connection(self.ip, self.port),
                    timeout=5.0,
                )
                # Drop any partial packet left over from the previous connection.
                self._rx_buffer = PacketStreamBuffer()
                self.state.connected = True
                self._protocol_version = 2
                self._saw_v2_marker = False
                self._device_model = None
                self._input_sources = []
                self._usk_key_type = None
                self._log_event(f"Connected to {self.ip}:{self.port}", direction="system")
                self._notify("connected")

                # Query initial switcher status
                await self._query_initial_state()

                # Process incoming bytes until the switcher closes the socket
                await self._read_stream()
                reason = "Connection closed by switcher"

            except asyncio.CancelledError:
                break
            except Exception as e:
                reason = f"Connection lost: {e}"

            if self.state.connected:
                self.state.connected = False
                self._log_event(reason, direction="system")
                self._notify("disconnected")
            await self._close_transport()

            if self._running:
                await asyncio.sleep(self.reconnect_interval)

    async def _read_stream(self):
        """Read incoming stream chunks and decode packets."""
        while self._running and self._reader:
            chunk = await self._reader.read(4096)
            if not chunk:
                # Socket closed by peer
                break

            self._rx_buffer.feed(chunk)
            packets = self._rx_buffer.extract_packets()
            for cmd in packets:
                try:
                    self._handle_incoming_command(cmd)
                except Exception as e:
                    logger.warning(f"Error handling incoming packet {cmd}: {e}")

    async def _query_initial_state(self):
        """Send standard GSP queries on initial connection (supports v2.x & v1.x firmware)."""
        queries = [
            GoStreamCommand(id="deviceType", type=CommandType.GET),
            GoStreamCommand(id="fwVersion", type=CommandType.GET),
            GoStreamCommand(id="inputList", type=CommandType.GET),
            GoStreamCommand(id="version", type=CommandType.GET),
            GoStreamCommand(id="pgmIndex", type=CommandType.GET),
            GoStreamCommand(id="pvwIndex", type=CommandType.GET),
            GoStreamCommand(id="ftbStatus", type=CommandType.GET),
            GoStreamCommand(id="ftb", type=CommandType.GET),
            GoStreamCommand(id="live", type=CommandType.GET),
            GoStreamCommand(id="liveStreamOutputStatus", type=CommandType.GET, value=[0]),
            GoStreamCommand(id="keyType", type=CommandType.GET, value=[0]),
            GoStreamCommand(id="keyOnAir", type=CommandType.GET, value=[0]),
            GoStreamCommand(id="keyOnAir", type=CommandType.GET),
            GoStreamCommand(id="pipFillSource", type=CommandType.GET, value=[0]),
            GoStreamCommand(id="pipSource", type=CommandType.GET),
            GoStreamCommand(id="pipSize", type=CommandType.GET, value=[0]),
            GoStreamCommand(id="pipXPosition", type=CommandType.GET, value=[0]),
            GoStreamCommand(id="pipYPosition", type=CommandType.GET, value=[0]),
        ]
        for cmd in queries:
            await self.send_command(cmd)
            await asyncio.sleep(0.01)

    # -------------------------------------------------------------------------
    # Wire Value Helpers (UI 1..6 <-> Hardware GSP Source / PiP Values)
    # -------------------------------------------------------------------------

    def _to_wire_source(self, ui_source: int) -> int:
        """Convert UI source (1..4=IN1..IN4, 5=AUX, 6=MP) to device wire sourceID."""
        if self._protocol_version == 1:
            if 1 <= ui_source <= 5:
                return ui_source - 1
            return 6
        # Firmware v2.x+
        if 1 <= ui_source <= 4:
            return ui_source
        if ui_source == GoStreamSource.AUX.value:
            if 5 in self._input_sources and 4001 not in self._input_sources:
                return 5
            return 4001
        if ui_source == GoStreamSource.MP.value:
            if 6 in self._input_sources and 3010 not in self._input_sources:
                return 6
            return 3010
        return ui_source

    def _from_wire_source(self, raw_source: Any) -> int:
        """Convert device wire sourceID to UI source (1..4, 5=AUX, 6=MP)."""
        try:
            src = int(raw_source)
        except (TypeError, ValueError):
            return normalize_source(raw_source)

        if self._protocol_version == 1:
            if 0 <= src <= 3:
                return src + 1
            if src == 4:
                return GoStreamSource.AUX.value
            return GoStreamSource.MP.value

        if 1 <= src <= 4:
            return src
        if src in (4001, 4002, 4003, 4004, 5):
            return GoStreamSource.AUX.value
        if src in (3010, 3011, 3020, 3021, 6):
            return GoStreamSource.MP.value
        return normalize_source(src)

    @staticmethod
    def _normalize_pip_size(size: Union[str, int, float, PipSize]) -> str:
        """Normalize PiP size preset to 'small', 'medium', or 'large'."""
        if isinstance(size, PipSize):
            return size.value
        s = str(size).strip().lower()
        if s in ("small", "medium", "large"):
            return s
        try:
            num = float(s)
            if num in (0, 0.25) or (7 <= num <= 28):
                return PipSize.SMALL.value
            if num in (1, 0.33) or (29 <= num <= 41):
                return PipSize.MEDIUM.value
            if num in (2, 0.5) or num >= 42:
                return PipSize.LARGE.value
        except ValueError:
            pass
        return PipSize.SMALL.value

    def _pip_coords_to_pos(self, x: float, y: float) -> str:
        """Map GSP (x, y) coordinates to closest UI PiP preset."""
        if abs(x) < 1.0 and abs(y) < 1.0:
            return PipPosition.CENTER.value
        vert = "top" if y < 0 else "bottom"
        horiz = "left" if x < 0 else "right"
        return f"{vert}_{horiz}"

    async def _stream_timer_loop(self):
        """Increment live streaming timer every second when active."""
        while self._running:
            try:
                await asyncio.sleep(1.0)
                if self.state.streaming and self.state.stream_start_time:
                    self.state.stream_duration_sec = int(time.time() - self.state.stream_start_time)
                    self._notify("timer_tick")
            except asyncio.CancelledError:
                break
            except Exception:
                pass

    # -------------------------------------------------------------------------
    # Command Sending & Protocol Handling
    # -------------------------------------------------------------------------

    async def send_command(self, cmd: Union[GoStreamCommand, dict]) -> bool:
        """
        Send a GSP command packet over the network (or apply to mock).
        """
        if isinstance(cmd, dict):
            cmd = GoStreamCommand.from_dict(cmd)

        self._log_event(f"TX: {cmd.id} ({cmd.type.value}) {cmd.value}", direction="tx", cmd_data=cmd.to_dict())

        # Mock Mode Handler
        if self.mock_mode:
            await self._simulate_mock_response(cmd)
            return True

        if not self.state.connected or not self._writer:
            logger.warning(f"Cannot send command {cmd.id}: not connected.")
            return False

        try:
            raw_packet = encode_packet(cmd)
            self._writer.write(raw_packet)
            await self._writer.drain()
            # Optimistically apply SET commands so the UI reflects user actions
            # immediately; hardware PUS/GET responses remain authoritative.
            if cmd.type == CommandType.SET:
                self._apply_command_state(cmd, is_rx=False)
                self._notify("state_update", extra={"command": cmd.to_dict()})
            return True
        except Exception as e:
            logger.error(f"Failed to transmit packet: {e}")
            self.state.connected = False
            self._notify("disconnected")
            return False

    def _handle_incoming_command(self, cmd: GoStreamCommand):
        """Process an incoming command or push event from the switcher."""
        self._log_event(f"RX: {cmd.id} ({cmd.type.value}) {cmd.value}", direction="rx", cmd_data=cmd.to_dict())
        self._apply_command_state(cmd, is_rx=True)
        self._notify("state_update", extra={"command": cmd.to_dict()})

    def _apply_command_state(self, cmd: GoStreamCommand, is_rx: bool):
        """Update SwitcherState from an incoming hardware packet or local SET command."""
        cid = cmd.id.lower()
        val = cmd.value or []

        if is_rx:
            if cid in (
                "devicetype",
                "fwversion",
                "inputlist",
                "ftbstatus",
                "pipfillsource",
                "livestreamoutputstatus",
                "keycount",
            ):
                self._saw_v2_marker = True
                self._protocol_version = 2
            elif cid in ("version", "pipsource", "liveinfo", "streamoutput") and not self._saw_v2_marker:
                self._protocol_version = 1

        # Device metadata (v2.x)
        if cid == "devicetype" and val:
            try:
                self._device_model = int(val[0])
            except (TypeError, ValueError):
                pass
        elif cid == "inputlist" and val:
            raw = ",".join(str(v) for v in val)
            parsed: List[int] = []
            for tok in raw.split(","):
                tok = tok.strip()
                if tok.lstrip("-").isdigit():
                    parsed.append(int(tok))
            if parsed:
                self._input_sources = parsed

        # PGM source update
        elif cid in ("pgmindex", "pgm", "program"):
            if val:
                if is_rx and not self._saw_v2_marker:
                    try:
                        v0 = int(val[0])
                        if v0 == 0:
                            self._protocol_version = 1
                        elif v0 >= 1000:
                            self._saw_v2_marker = True
                            self._protocol_version = 2
                    except (TypeError, ValueError):
                        pass
                self.state.pgm = self._from_wire_source(val[0])

        # PVW source update
        elif cid in ("pvwindex", "pvw", "preview"):
            if val:
                if is_rx and not self._saw_v2_marker:
                    try:
                        v0 = int(val[0])
                        if v0 == 0:
                            self._protocol_version = 1
                        elif v0 >= 1000:
                            self._saw_v2_marker = True
                            self._protocol_version = 2
                    except (TypeError, ValueError):
                        pass
                self.state.pvw = self._from_wire_source(val[0])

        # Cut transition (optimistic/mock only; hardware pushes pgmIndex/pvwIndex)
        elif cid in ("cuttransition", "cut"):
            if not is_rx:
                self.state.pgm, self.state.pvw = self.state.pvw, self.state.pgm

        # Auto transition (hardware pushes status ints 0/1/2 plus pgmIndex/pvwIndex)
        elif cid in ("autotransition", "auto"):
            if not is_rx:
                self.state.pgm, self.state.pvw = self.state.pvw, self.state.pgm

        # Live Streaming state
        elif cid in ("live", "stream", "streaming", "liveoutput"):
            if val:
                is_live = bool(val[0] in (1, "1", True, "on", "live"))
                if is_live and not self.state.streaming:
                    self.state.streaming = True
                    self.state.stream_start_time = time.time()
                elif not is_live:
                    self.state.streaming = False
                    self.state.stream_start_time = None
                    self.state.stream_duration_sec = 0

        elif cid in ("livestreamoutputstatus", "liveinfo"):
            if len(val) >= 2:
                try:
                    is_live = int(val[1]) == 1
                except (TypeError, ValueError):
                    is_live = bool(val[1])
                if is_live and not self.state.streaming:
                    self.state.streaming = True
                    self.state.stream_start_time = time.time()
                elif not is_live and int(val[0]) == 0:
                    self.state.streaming = False
                    self.state.stream_start_time = None
                    self.state.stream_duration_sec = 0

        # USK Key Type
        elif cid in ("keytype", "upstreamkeytype"):
            if len(val) >= 2:
                if int(val[0]) == 0:
                    self._usk_key_type = str(val[1]).upper()
            elif len(val) == 1:
                if str(val[0]) in ("3", "PIP", "pip"):
                    self._usk_key_type = "PIP"
                else:
                    self._usk_key_type = str(val[0]).upper()

        # PiP Enable / Key On Air
        elif cid in ("keyonair", "pip", "pipenable", "keypvw", "keypgm", "usk"):
            if len(val) >= 2:
                try:
                    if int(val[0]) == 0:
                        self.state.pip_enabled = bool(val[1] in (1, "1", True, "true", "on", "enable"))
                except (TypeError, ValueError):
                    pass
            elif len(val) == 1:
                self.state.pip_enabled = bool(val[0] in (1, "1", True, "true", "on", "enable"))
            elif not is_rx:
                self.state.pip_enabled = not self.state.pip_enabled

        # PiP Source
        elif cid in ("pipfillsource", "pipsource", "usksource"):
            if len(val) >= 2:
                if int(val[0]) == 0:
                    self.state.pip_source = self._from_wire_source(val[1])
            elif len(val) == 1:
                self.state.pip_source = self._from_wire_source(val[0])

        # PiP Position (preset string or x/y coordinates)
        elif cid in ("pipposition", "pip_pos"):
            if val:
                self.state.pip_position = str(val[0])
        elif cid == "pipxposition":
            raw_x = val[1] if len(val) >= 2 else (val[0] if len(val) == 1 else None)
            if raw_x is not None:
                try:
                    self._pip_x = float(raw_x)
                    self.state.pip_position = self._pip_coords_to_pos(self._pip_x, self._pip_y)
                except (TypeError, ValueError):
                    pass
        elif cid == "pipyposition":
            raw_y = val[1] if len(val) >= 2 else (val[0] if len(val) == 1 else None)
            if raw_y is not None:
                try:
                    self._pip_y = float(raw_y)
                    self.state.pip_position = self._pip_coords_to_pos(self._pip_x, self._pip_y)
                except (TypeError, ValueError):
                    pass

        # PiP Size
        elif cid in ("pipsize", "pip_size"):
            raw_size = val[1] if len(val) >= 2 else (val[0] if len(val) == 1 else None)
            if raw_size is not None:
                self.state.pip_size = self._normalize_pip_size(raw_size)

        # Fade to Black
        elif cid in ("ftb", "ftbstatus"):
            if val:
                try:
                    self.state.ftb_active = int(val[0]) != 0
                except (TypeError, ValueError):
                    self.state.ftb_active = bool(val[0] in (1, "1", True, "on"))
            elif not is_rx:
                self.state.ftb_active = not self.state.ftb_active

    async def _simulate_mock_response(self, cmd: GoStreamCommand):
        """Simulate physical switcher responses in mock mode."""
        await asyncio.sleep(0.02)  # Tiny simulated network latency
        if cmd.type == CommandType.SET:
            self._apply_command_state(cmd, is_rx=False)

        # Push mock event back to listeners
        pus_cmd = GoStreamCommand(id=cmd.id, type=CommandType.PUS, value=cmd.value)
        self._notify("state_update", extra={"command": pus_cmd.to_dict()})

    # -------------------------------------------------------------------------
    # High-Level Switcher Control Methods (GSP Wire Commands)
    # -------------------------------------------------------------------------

    async def set_pgm(self, source: Union[int, str, GoStreamSource]) -> bool:
        """Switch Program (PGM) bus live output source (1..4, AUX, MP)."""
        wire_src = self._to_wire_source(normalize_source(source))
        cmd = GoStreamCommand(id="pgmIndex", type=CommandType.SET, value=[wire_src])
        return await self.send_command(cmd)

    async def set_pvw(self, source: Union[int, str, GoStreamSource]) -> bool:
        """Switch Preview (PVW) bus source (1..4, AUX, MP)."""
        wire_src = self._to_wire_source(normalize_source(source))
        cmd = GoStreamCommand(id="pvwIndex", type=CommandType.SET, value=[wire_src])
        return await self.send_command(cmd)

    async def cut(self) -> bool:
        """Execute an immediate CUT transition between Program and Preview."""
        cmd = GoStreamCommand(id="cutTransition", type=CommandType.SET)
        return await self.send_command(cmd)

    async def auto(self) -> bool:
        """Execute an automated AUTO transition between Program and Preview."""
        cmd = GoStreamCommand(id="autoTransition", type=CommandType.SET)
        return await self.send_command(cmd)

    async def ftb(self, enable: Optional[bool] = None) -> bool:
        """Toggle or set Fade to Black (FTB)."""
        if enable is not None and bool(enable) == self.state.ftb_active:
            return True
        cmd = GoStreamCommand(id="ftb", type=CommandType.SET)
        return await self.send_command(cmd)

    async def start_streaming(self) -> bool:
        """Start hardware live streaming broadcast."""
        cmd = GoStreamCommand(id="live", type=CommandType.SET, value=[1])
        return await self.send_command(cmd)

    async def stop_streaming(self) -> bool:
        """Stop hardware live streaming broadcast."""
        cmd = GoStreamCommand(id="live", type=CommandType.SET, value=[0])
        return await self.send_command(cmd)

    async def toggle_streaming(self) -> bool:
        """Toggle live streaming state."""
        new_state = 0 if self.state.streaming else 1
        cmd = GoStreamCommand(id="live", type=CommandType.SET, value=[new_state])
        return await self.send_command(cmd)

    async def set_pip_enable(self, enable: bool) -> bool:
        """Enable or disable Picture-in-Picture (PiP) layer."""
        if self._protocol_version == 1:
            if self._usk_key_type != "PIP":
                await self.send_command(GoStreamCommand(id="upStreamKeyType", type=CommandType.SET, value=[3]))
                if not self.mock_mode:
                    await asyncio.sleep(0.05)
            cmd = GoStreamCommand(id="keyOnAir", type=CommandType.SET, value=[1 if enable else 0])
            return await self.send_command(cmd)

        if self._usk_key_type != "PIP":
            await self.send_command(GoStreamCommand(id="keyType", type=CommandType.SET, value=[0, "PIP"]))
            if not self.mock_mode:
                await asyncio.sleep(0.05)
        cmd = GoStreamCommand(id="keyOnAir", type=CommandType.SET, value=[0, bool(enable)])
        return await self.send_command(cmd)

    async def toggle_pip(self) -> bool:
        """Toggle Picture-in-Picture (PiP) on or off."""
        return await self.set_pip_enable(not self.state.pip_enabled)

    async def set_pip_source(self, source: Union[int, str, GoStreamSource]) -> bool:
        """Set the video input displayed inside the PiP overlay."""
        wire_src = self._to_wire_source(normalize_source(source))
        if self._protocol_version == 1:
            cmd = GoStreamCommand(id="pipSource", type=CommandType.SET, value=[wire_src])
        else:
            cmd = GoStreamCommand(id="pipFillSource", type=CommandType.SET, value=[0, wire_src])
        return await self.send_command(cmd)

    async def set_pip_position(self, position: Union[str, PipPosition]) -> bool:
        """Set PiP screen placement (top_left, top_right, bottom_left, bottom_right, center)."""
        pos_str = position.value if isinstance(position, PipPosition) else str(position).strip().lower()
        pct = {"small": 0.25, "medium": 0.33, "large": 0.50}.get(self.state.pip_size, 0.25)
        half_w = 16.0
        half_h = 16.0 if self._device_model == 10 else 9.0
        edge_x = round(half_w * (1.0 - pct) - 0.5, 1)
        edge_y = round(half_h * (1.0 - pct) - 0.5, 1)

        coords = {
            PipPosition.TOP_LEFT.value: (-edge_x, -edge_y),
            PipPosition.TOP_RIGHT.value: (edge_x, -edge_y),
            PipPosition.BOTTOM_LEFT.value: (-edge_x, edge_y),
            PipPosition.BOTTOM_RIGHT.value: (edge_x, edge_y),
            PipPosition.CENTER.value: (0.0, 0.0),
        }
        x_val, y_val = coords.get(pos_str, (edge_x, edge_y))

        if self._protocol_version == 1:
            ok_x = await self.send_command(GoStreamCommand(id="pipXPosition", type=CommandType.SET, value=[x_val]))
            ok_y = await self.send_command(GoStreamCommand(id="pipYPosition", type=CommandType.SET, value=[y_val]))
        else:
            ok_x = await self.send_command(GoStreamCommand(id="pipXPosition", type=CommandType.SET, value=[0, x_val]))
            ok_y = await self.send_command(GoStreamCommand(id="pipYPosition", type=CommandType.SET, value=[0, y_val]))
        return ok_x and ok_y

    async def set_pip_size(self, size: Union[str, PipSize]) -> bool:
        """Set PiP overlay scale (small, medium, large)."""
        size_str = self._normalize_pip_size(size)
        if self._protocol_version == 1:
            size_val = {"small": 0, "medium": 1, "large": 2}.get(size_str, 0)
            cmd = GoStreamCommand(id="pipSize", type=CommandType.SET, value=[size_val])
        else:
            size_val = {"small": 25, "medium": 33, "large": 50}.get(size_str, 25)
            cmd = GoStreamCommand(id="pipSize", type=CommandType.SET, value=[0, size_val])
        if not await self.send_command(cmd):
            return False
        # The corner coordinates depend on the size, so re-send the position.
        self.state.pip_size = size_str
        return await self.set_pip_position(self.state.pip_position)
