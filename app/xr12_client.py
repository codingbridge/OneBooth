"""
Behringer XR12 UDP / OSC Client & State Controller.
Supports asynchronous UDP communication, automatic state synchronization,
heartbeat (/xremote), and Virtual / Mock simulation fallback.
"""

import asyncio
import logging
import time
from typing import Callable, Dict, List, Optional, Set

from app.models import ChannelState, MainState, MixerFullState, MixerStatus
from app.osc import (
    build_osc_message,
    db_to_fader,
    fader_to_db,
    format_db,
    parse_osc_message,
)

logger = logging.getLogger("XR12Client")
logging.basicConfig(level=logging.INFO)


class XR12Protocol(asyncio.DatagramProtocol):
    def __init__(self, on_message: Callable[[str, List], None]):
        self.on_message = on_message
        self.transport: Optional[asyncio.DatagramTransport] = None

    def connection_made(self, transport: asyncio.DatagramTransport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr):
        try:
            osc_addr, osc_args = parse_osc_message(data)
            if osc_addr:
                self.on_message(osc_addr, osc_args)
        except Exception as e:
            logger.error(f"Error parsing datagram from {addr}: {e}")

    def error_received(self, exc):
        logger.debug(f"UDP protocol notice: {exc}")


class XR12Client:
    def __init__(
        self,
        ip: str = "192.168.1.44",
        port: int = 10024,
        num_channels: int = 6,
        mock_mode: bool = False,
    ):
        self.ip = ip
        self.port = port
        self.num_channels = num_channels
        self.mock_mode = mock_mode

        # Mixer connection tracking
        self.connected = False
        self.device_name = "XR12 (Virtual)" if mock_mode else "XR12"
        self.firmware = "1.18"
        self.last_response_time: Optional[float] = None

        # Audio state initialized to standard defaults
        # Channels 1-8
        self.channels: Dict[int, ChannelState] = {}
        for ch in range(1, num_channels + 1):
            default_fader = 0.75 if ch <= 4 else 0.0  # Ch 1-4 unity gain, others down
            db_val = fader_to_db(default_fader)
            self.channels[ch] = ChannelState(
                id=ch,
                name=f"Mic {ch}",
                fader=round(default_fader, 4),
                db=db_val,
                db_display=format_db(db_val),
                mute=False,
                phantom=False,
                color=ch,
            )

        # Main LR Stereo Master
        main_default_fader = 0.75  # Unity 0.0 dB
        main_db = fader_to_db(main_default_fader)
        self.main = MainState(
            name="Main LR",
            fader=round(main_default_fader, 4),
            db=main_db,
            db_display=format_db(main_db),
            mute=False,
        )

        # Networking
        self.transport: Optional[asyncio.DatagramTransport] = None
        self.protocol: Optional[XR12Protocol] = None
        self._keepalive_task: Optional[asyncio.Task] = None
        self._ws_listeners: Set[Callable[[dict], None]] = set()
        self._running = False

    def add_listener(self, listener: Callable[[dict], None]):
        self._ws_listeners.add(listener)

    def remove_listener(self, listener: Callable[[dict], None]):
        self._ws_listeners.discard(listener)

    def _broadcast(self, event_type: str, data: dict):
        payload = {"type": event_type, "data": data, "timestamp": time.time()}
        for listener in list(self._ws_listeners):
            try:
                listener(payload)
            except Exception as e:
                logger.debug(f"Broadcast listener failed: {e}")

    async def start(self):
        """Start UDP network transport and background sync tasks."""
        self._running = True
        await self._init_udp()
        self._keepalive_task = asyncio.create_task(self._keepalive_loop())
        logger.info(f"XR12 Client started for {self.ip}:{self.port} (Mock={self.mock_mode})")

    async def stop(self):
        """Clean shutdown of UDP socket and background tasks."""
        self._running = False
        if self._keepalive_task:
            self._keepalive_task.cancel()
            try:
                await self._keepalive_task
            except asyncio.CancelledError:
                pass
        if self.transport:
            self.transport.close()
            self.transport = None
        logger.info("XR12 Client stopped.")

    async def _init_udp(self):
        """Initialize or re-initialize the local UDP socket."""
        if self.transport:
            self.transport.close()
            self.transport = None

        loop = asyncio.get_running_loop()
        try:
            # Bind to 0.0.0.0 on an ephemeral port to send to and receive from mixer
            transport, protocol = await loop.create_datagram_endpoint(
                lambda: XR12Protocol(self._handle_incoming_osc),
                local_addr=("0.0.0.0", 0),
            )
            self.transport = transport
            self.protocol = protocol
            logger.info("UDP transport established.")
        except Exception as e:
            logger.error(f"Failed to create UDP endpoint: {e}")

    def send_osc(self, address: str, *args):
        """Send an OSC message to the XR12 over UDP."""
        if self.mock_mode or not self.transport:
            return

        msg_bytes = build_osc_message(address, *args)
        try:
            self.transport.sendto(msg_bytes, (self.ip, self.port))
        except Exception as e:
            logger.debug(f"Failed to send OSC packet to {self.ip}:{self.port}: {e}")

    def _handle_incoming_osc(self, address: str, args: List):
        """Dispatch incoming OSC messages from Behringer XR12."""
        self.last_response_time = time.time()
        if not self.connected:
            self.connected = True
            logger.info(f"Received OSC from Behringer XR12 at {self.ip}:{self.port}. Connected!")
            self._broadcast("connection", self.get_status().model_dump())

        # 1. Channel fader: /ch/01/mix/fader ... /ch/08/mix/fader
        if address.startswith("/ch/") and address.endswith("/mix/fader"):
            parts = address.split("/")
            try:
                ch_idx = int(parts[2])
                if 1 <= ch_idx <= self.num_channels and args:
                    fader_val = max(0.0, min(1.0, float(args[0])))
                    db_val = fader_to_db(fader_val)
                    self.channels[ch_idx].fader = round(fader_val, 4)
                    self.channels[ch_idx].db = db_val
                    self.channels[ch_idx].db_display = format_db(db_val)
                    self._broadcast("channel_update", self.channels[ch_idx].model_dump())
            except Exception as e:
                logger.error(f"Error handling channel fader {address}: {e}")

        # 2. Channel mute / on: /ch/01/mix/on (0 = muted, 1 = unmuted)
        elif address.startswith("/ch/") and address.endswith("/mix/on"):
            parts = address.split("/")
            try:
                ch_idx = int(parts[2])
                if 1 <= ch_idx <= self.num_channels and args:
                    on_val = int(args[0])
                    mute_state = (on_val == 0)
                    self.channels[ch_idx].mute = mute_state
                    self._broadcast("channel_update", self.channels[ch_idx].model_dump())
            except Exception as e:
                logger.error(f"Error handling channel on/mute {address}: {e}")

        # 3. Channel Name: /ch/01/config/name
        elif address.startswith("/ch/") and address.endswith("/config/name"):
            parts = address.split("/")
            try:
                ch_idx = int(parts[2])
                if 1 <= ch_idx <= self.num_channels and args:
                    name_val = str(args[0])
                    if name_val.strip():
                        self.channels[ch_idx].name = name_val.strip()
                        self._broadcast("channel_update", self.channels[ch_idx].model_dump())
            except Exception as e:
                logger.error(f"Error handling channel name {address}: {e}")

        # 3b. Channel Gain: /headamp/01/gain or /ch/01/preamp/gain (X-Air is 1-based)
        elif (address.startswith("/headamp/") and address.endswith("/gain")) or (
            address.startswith("/ch/") and address.endswith("/preamp/gain")
        ):
            parts = address.split("/")
            try:
                ch_idx = int(parts[2])
                if 1 <= ch_idx <= self.num_channels and args:
                    g_val = max(0.0, min(1.0, float(args[0])))
                    self.channels[ch_idx].gain = round(g_val, 4)
                    self.channels[ch_idx].gain_db = round(-12.0 + 72.0 * g_val, 1)
                    self._broadcast("channel_update", self.channels[ch_idx].model_dump())
            except Exception as e:
                logger.error(f"Error handling channel gain {address}: {e}")

        # 3c. Channel +48V Phantom Power: /headamp/01/phantom (X-Air is 1-based)
        elif address.startswith("/headamp/") and address.endswith("/phantom"):
            parts = address.split("/")
            try:
                ch_idx = int(parts[2])
                if 1 <= ch_idx <= self.num_channels and args:
                    raw = args[0]
                    p_state = (str(raw).strip().upper() == "ON") if isinstance(raw, str) else bool(int(raw))
                    self.channels[ch_idx].phantom = p_state
                    self._broadcast("channel_update", self.channels[ch_idx].model_dump())
            except Exception as e:
                logger.error(f"Error handling channel phantom {address}: {e}")

        # 4. Main LR Fader: /lr/mix/fader
        elif address == "/lr/mix/fader" and args:
            try:
                fader_val = max(0.0, min(1.0, float(args[0])))
                db_val = fader_to_db(fader_val)
                self.main.fader = round(fader_val, 4)
                self.main.db = db_val
                self.main.db_display = format_db(db_val)
                self._broadcast("main_update", self.main.model_dump())
            except Exception as e:
                logger.error(f"Error handling main fader {address}: {e}")

        # 5. Main LR Mute / On: /lr/mix/on (0 = muted, 1 = unmuted)
        elif address == "/lr/mix/on" and args:
            try:
                on_val = int(args[0])
                mute_state = (on_val == 0)
                self.main.mute = mute_state
                self._broadcast("main_update", self.main.model_dump())
            except Exception as e:
                logger.error(f"Error handling main on/mute {address}: {e}")

        # 6. Mixer Info response: /xinfo
        elif address == "/xinfo":
            try:
                # args: [ip, name, model, firmware] e.g. ['192.168.1.1', 'XR12-12-34-56', 'XR12', '1.18']
                if len(args) >= 3:
                    self.device_name = str(args[2])
                if len(args) >= 4:
                    self.firmware = str(args[3])
                self.connected = True
                self._broadcast("connection", self.get_status().model_dump())
            except Exception as e:
                logger.error(f"Error handling /xinfo: {e}")

    async def _keepalive_loop(self):
        """
        Background heartbeat loop:
        Sends /xremote every 7 seconds to maintain active OSC feedback subscription.
        Monitors connection timeout.
        """
        while self._running:
            try:
                if not self.mock_mode:
                    # Query mixer info and subscribe to changes
                    self.send_osc("/xremote")
                    self.send_osc("/xinfo")

                    # Check heartbeat timeout
                    if self.connected and self.last_response_time:
                        if time.time() - self.last_response_time > 15.0:
                            logger.warning("No response from XR12 for 15s. Marked disconnected.")
                            self.connected = False
                            self._broadcast("connection", self.get_status().model_dump())
                else:
                    # Virtual mode always connected
                    if not self.connected:
                        self.connected = True
                        self._broadcast("connection", self.get_status().model_dump())

            except Exception as e:
                logger.debug(f"Heartbeat loop exception: {e}")

            await asyncio.sleep(7.0)

    async def query_all_mixer_state(self):
        """Send OSC queries for all channel states and main fader."""
        if self.mock_mode:
            return

        # Query mixer info
        self.send_osc("/xinfo")
        await asyncio.sleep(0.05)

        # Query channels 1-6
        for ch in range(1, self.num_channels + 1):
            ch_str = f"{ch:02d}"
            self.send_osc(f"/ch/{ch_str}/mix/fader")
            self.send_osc(f"/ch/{ch_str}/mix/on")
            self.send_osc(f"/ch/{ch_str}/config/name")
            self.send_osc(f"/headamp/{ch_str}/gain")
            self.send_osc(f"/headamp/{ch_str}/phantom")
            await asyncio.sleep(0.02)

        # Query Main LR
        self.send_osc("/lr/mix/fader")
        self.send_osc("/lr/mix/on")
        self.send_osc("/xremote")

    # --- Public Control Methods ---

    def set_channel_fader(self, channel_id: int, fader_value: float) -> ChannelState:
        """Set channel fader level (0.0 to 1.0)."""
        if channel_id not in self.channels:
            raise ValueError(f"Channel {channel_id} out of range (1-{self.num_channels})")

        f = max(0.0, min(1.0, float(fader_value)))
        db_val = fader_to_db(f)

        # Update local model
        ch = self.channels[channel_id]
        ch.fader = round(f, 4)
        ch.db = db_val
        ch.db_display = format_db(db_val)

        # Send OSC to XR12
        ch_str = f"{channel_id:02d}"
        self.send_osc(f"/ch/{ch_str}/mix/fader", f)

        # Broadcast update to web clients
        self._broadcast("channel_update", ch.model_dump())
        return ch

    def set_channel_db(self, channel_id: int, db_value: float) -> ChannelState:
        """Set channel level by decibel value."""
        fader_val = db_to_fader(db_value)
        return self.set_channel_fader(channel_id, fader_val)

    def set_channel_gain(self, channel_id: int, gain_value: float) -> ChannelState:
        """Set channel preamp gain (0.0 to 1.0, mapping to -12 dB to +60 dB)."""
        if channel_id not in self.channels:
            raise ValueError(f"Channel {channel_id} out of range (1-{self.num_channels})")

        g = max(0.0, min(1.0, float(gain_value)))
        ch = self.channels[channel_id]
        ch.gain = round(g, 4)
        ch.gain_db = round(-12.0 + 72.0 * g, 1)

        ch_str = f"{channel_id:02d}"
        self.send_osc(f"/headamp/{ch_str}/gain", g)
        self.send_osc(f"/ch/{ch_str}/preamp/gain", g)

        self._broadcast("channel_update", ch.model_dump())
        return ch

    def set_channel_phantom(self, channel_id: int, phantom: bool) -> ChannelState:
        """
        Set +48V phantom power state for a channel preamp.
        In Behringer X-Air OSC: /headamp/XX/phantom = 1 (ON), 0 (OFF).
        """
        if channel_id not in self.channels:
            raise ValueError(f"Channel {channel_id} out of range (1-{self.num_channels})")

        ch = self.channels[channel_id]
        ch.phantom = bool(phantom)

        ch_str = f"{channel_id:02d}"
        self.send_osc(f"/headamp/{ch_str}/phantom", 1 if ch.phantom else 0)

        self._broadcast("channel_update", ch.model_dump())
        return ch

    def set_channel_mute(self, channel_id: int, mute: bool) -> ChannelState:
        """
        Set channel mute state.
        In Behringer OSC: /ch/XX/mix/on = 1 (unmuted / active), 0 (muted / off).
        """
        if channel_id not in self.channels:
            raise ValueError(f"Channel {channel_id} out of range (1-{self.num_channels})")

        ch = self.channels[channel_id]
        ch.mute = bool(mute)

        # /ch/XX/mix/on: 1 if active (unmuted), 0 if muted
        on_val = 0 if mute else 1
        ch_str = f"{channel_id:02d}"
        self.send_osc(f"/ch/{ch_str}/mix/on", on_val)

        self._broadcast("channel_update", ch.model_dump())
        return ch

    def set_channel_name(self, channel_id: int, name: str) -> ChannelState:
        """Set channel label name (max 16 chars)."""
        if channel_id not in self.channels:
            raise ValueError(f"Channel {channel_id} out of range (1-{self.num_channels})")

        ch = self.channels[channel_id]
        clean_name = name.strip()[:16]
        ch.name = clean_name

        ch_str = f"{channel_id:02d}"
        self.send_osc(f"/ch/{ch_str}/config/name", clean_name)

        self._broadcast("channel_update", ch.model_dump())
        return ch

    def set_main_fader(self, fader_value: float) -> MainState:
        """Set Main LR fader level (0.0 to 1.0)."""
        f = max(0.0, min(1.0, float(fader_value)))
        db_val = fader_to_db(f)

        self.main.fader = round(f, 4)
        self.main.db = db_val
        self.main.db_display = format_db(db_val)

        self.send_osc("/lr/mix/fader", f)
        self._broadcast("main_update", self.main.model_dump())
        return self.main

    def set_main_db(self, db_value: float) -> MainState:
        """Set Main LR level by decibel value."""
        fader_val = db_to_fader(db_value)
        return self.set_main_fader(fader_val)

    def set_main_mute(self, mute: bool) -> MainState:
        """
        Set Main LR mute state.
        In Behringer OSC: /lr/mix/on = 1 (unmuted / active), 0 (muted / off).
        """
        self.main.mute = bool(mute)
        on_val = 0 if mute else 1
        self.send_osc("/lr/mix/on", on_val)
        self._broadcast("main_update", self.main.model_dump())
        return self.main

    def mute_all_mics(self, mute: bool = True):
        """Mute or unmute all mic channels (1-8)."""
        for ch_id in self.channels:
            self.set_channel_mute(ch_id, mute)

    def reconfigure(self, ip: str, port: int = 10024, mock_mode: bool = False):
        """Switch target mixer IP / port or toggle Virtual / Mock mode."""
        self.ip = ip
        self.port = port
        self.mock_mode = mock_mode
        self.connected = True if mock_mode else False
        self.device_name = "XR12 (Virtual)" if mock_mode else "XR12"
        self.last_response_time = time.time() if mock_mode else None

        # Re-initialize socket
        asyncio.create_task(self._reinit_and_sync())

    async def _reinit_and_sync(self):
        await self._init_udp()
        if not self.mock_mode:
            await self.query_all_mixer_state()
        self._broadcast("connection", self.get_status().model_dump())

    def get_status(self) -> MixerStatus:
        return MixerStatus(
            ip=self.ip,
            port=self.port,
            connected=self.connected or self.mock_mode,
            mock_mode=self.mock_mode,
            device_name=self.device_name,
            firmware=self.firmware,
            last_response_time=self.last_response_time,
        )

    def get_full_state(self) -> MixerFullState:
        return MixerFullState(
            status=self.get_status(),
            channels=[self.channels[i] for i in sorted(self.channels.keys())],
            main=self.main,
        )
