"""
Comprehensive Unit Tests for Osee GoStream Deck Control Suite
"""

import asyncio
import pytest
from starlette.testclient import TestClient

from app.devices.gostream.protocol import (
    CommandType,
    GoStreamCommand,
    GoStreamSource,
    PacketStreamBuffer,
    PipPosition,
    PipSize,
    crc16_modbus,
    decode_packet,
    encode_packet,
)
from app.devices.gostream.client import OseeGoStreamClient, normalize_source


# =============================================================================
# Protocol Tests
# =============================================================================

def test_crc16_modbus():
    """Verify CRC16 Modbus against standard test vector '123456789' -> 0x4B37."""
    data = b"123456789"
    assert crc16_modbus(data) == 0x4B37


def test_packet_encode_decode():
    """Test round-trip packet encoding and decoding."""
    cmd = GoStreamCommand(id="pgmIndex", type=CommandType.SET, value=[1])
    raw = encode_packet(cmd)

    assert raw.startswith(b"\xeb\xa6\x00")
    decoded, consumed = decode_packet(raw)

    assert consumed == len(raw)
    assert decoded is not None
    assert decoded.id == "pgmIndex"
    assert decoded.type == CommandType.SET
    assert decoded.value == [1]


def test_packet_encode_no_value():
    """Test parameterless GSP commands omit the value key on the wire."""
    cmd = GoStreamCommand(id="cutTransition", type=CommandType.SET)
    raw = encode_packet(cmd)

    assert raw.startswith(b"\xeb\xa6\x00")
    assert b'"value"' not in raw
    decoded, consumed = decode_packet(raw)
    assert consumed == len(raw)
    assert decoded is not None
    assert decoded.id == "cutTransition"
    assert decoded.type == CommandType.SET


def test_real_hardware_tcp_commands():
    """Verify exact GSP packets emitted over TCP for v2.x and v1.x hardware."""
    captured = []

    class FakeWriter:
        def write(self, data: bytes):
            captured.append(data)

        async def drain(self):
            pass

    async def _run():
        client = OseeGoStreamClient(mock_mode=False)
        client.state.connected = True
        client._writer = FakeWriter()

        await client.set_pgm(3)
        await client.set_pgm("aux")
        await client.cut()
        await client.set_pip_enable(True)
        await client.set_pip_size("large")

        cmds = []
        for raw in captured:
            cmd, _ = decode_packet(raw)
            assert cmd is not None
            cmds.append(cmd)

        assert cmds[0].id == "pgmIndex" and cmds[0].value == [3]
        assert cmds[1].id == "pgmIndex" and cmds[1].value == [4001]
        assert cmds[2].id == "cutTransition"
        assert cmds[3].id == "keyType" and cmds[3].value == [0, "PIP"]
        assert cmds[4].id == "keyOnAir" and cmds[4].value == [0, True]
        assert cmds[5].id == "pipSize" and cmds[5].value == [0, 50]
        # Position is re-sent for the new size so the PiP stays in its corner (bottom_right, 50%).
        assert cmds[6].id == "pipXPosition" and cmds[6].value == [0, 7.5]
        assert cmds[7].id == "pipYPosition" and cmds[7].value == [0, 4.0]

        # Simulate hardware cutTransition PUS echo after optimistic cut()
        client.state.pgm = 1
        client.state.pvw = 2
        await client.cut()
        assert client.state.pgm == 2 and client.state.pvw == 1
        client._handle_incoming_command(GoStreamCommand(id="cutTransition", type=CommandType.PUS))
        assert client.state.pgm == 2 and client.state.pvw == 1

        # Simulate v1.x firmware response and check v1.x source mapping
        client._handle_incoming_command(GoStreamCommand(id="version", type=CommandType.PUS, value=["1.2.0"]))
        captured.clear()
        await client.set_pgm(3)
        cmd_v1, _ = decode_packet(captured[0])
        assert cmd_v1 is not None
        assert cmd_v1.id == "pgmIndex" and cmd_v1.value == [2]

    asyncio.run(_run())


def test_packet_stream_buffer_chunking():
    """Test buffer accumulation when packets are split across multiple chunks."""
    cmd1 = GoStreamCommand(id="pgm", type=CommandType.SET, value=[2])
    cmd2 = GoStreamCommand(id="cut", type=CommandType.SET, value=[])

    raw1 = encode_packet(cmd1)
    raw2 = encode_packet(cmd2)
    combined = raw1 + raw2

    buf = PacketStreamBuffer()

    # Feed first half of combined data
    split_pt = len(raw1) - 4
    buf.feed(combined[:split_pt])
    packets = buf.extract_packets()
    assert len(packets) == 0  # Incomplete, no packet yet

    # Feed remainder
    buf.feed(combined[split_pt:])
    packets = buf.extract_packets()
    assert len(packets) == 2
    assert packets[0].id == "pgm"
    assert packets[1].id == "cut"


# =============================================================================
# Switcher Client Tests (Mock Mode)
# =============================================================================

def test_client_view_switching():
    async def _run():
        client = OseeGoStreamClient(mock_mode=True)
        await client.start()

        # Test initial state
        assert client.state.connected is True
        assert client.state.mock_mode is True

        # PGM / PVW selection
        await client.set_pgm(3)
        assert client.state.pgm == 3

        await client.set_pvw(4)
        assert client.state.pvw == 4

        # Cut transition (swaps PGM and PVW)
        await client.cut()
        assert client.state.pgm == 4
        assert client.state.pvw == 3

        # Auto transition (swaps PGM and PVW)
        await client.auto()
        assert client.state.pgm == 3
        assert client.state.pvw == 4

        # FTB
        assert client.state.ftb_active is False
        await client.ftb()
        assert client.state.ftb_active is True
        await client.ftb()
        assert client.state.ftb_active is False

        await client.stop()

    asyncio.run(_run())


def test_client_streaming_control():
    async def _run():
        client = OseeGoStreamClient(mock_mode=True)
        await client.start()

        assert client.state.streaming is False

        # Start Streaming
        await client.start_streaming()
        assert client.state.streaming is True
        assert client.state.stream_start_time is not None

        # Stop Streaming
        await client.stop_streaming()
        assert client.state.streaming is False
        assert client.state.stream_start_time is None

        # Toggle Streaming
        await client.toggle_streaming()
        assert client.state.streaming is True
        await client.toggle_streaming()
        assert client.state.streaming is False

        await client.stop()

    asyncio.run(_run())


def test_client_detects_switcher_closing_connection():
    """When the switcher closes the socket, the client must report itself offline."""
    async def _run():
        accepted = asyncio.Event()

        async def handle(reader, writer):
            accepted.set()
            await asyncio.sleep(0.05)
            writer.close()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        events = []
        client = OseeGoStreamClient(ip="127.0.0.1", port=port, reconnect_interval=60)
        client.add_listener(lambda payload: events.append(payload["type"]))
        await client.start()
        try:
            await asyncio.wait_for(accepted.wait(), 2)
            for _ in range(100):
                if "disconnected" in events:
                    break
                await asyncio.sleep(0.02)
            assert "disconnected" in events
            assert client.state.connected is False
            assert client._writer is None
            assert await client.set_pgm(2) is False
        finally:
            await client.stop()
            server.close()
            await server.wait_closed()

    asyncio.run(_run())


def test_client_pip_control():
    async def _run():
        client = OseeGoStreamClient(mock_mode=True)
        await client.start()

        assert client.state.pip_enabled is False

        # Enable / Disable PiP
        await client.set_pip_enable(True)
        assert client.state.pip_enabled is True

        await client.toggle_pip()
        assert client.state.pip_enabled is False

        # Set PiP Source
        await client.set_pip_source(4)
        assert client.state.pip_source == 4

        # Set PiP Position
        await client.set_pip_position("top_left")
        assert client.state.pip_position == "top_left"

        # Set PiP Size
        await client.set_pip_size("large")
        assert client.state.pip_size == "large"

        await client.stop()

    asyncio.run(_run())
