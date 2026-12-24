"""
Osee GoStream Protocol (GSP) Framing & Serialization
Implements binary packet wrapping, Modbus CRC-16 calculation, and JSON command formatting.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, List, Optional, Tuple, Union


# Magic framing constants
# GSP header is 0xA6EB as a little-endian uint16 -> 0xEB 0xA6 on the wire
HEADER_BYTES = b"\xeb\xa6"
PROTO_ID = 0x00
HEADER_SIZE = 5  # 2 bytes Header + 1 byte ProtoID + 2 bytes Length


def crc16_modbus(data: bytes) -> int:
    """
    Calculate 16-bit Modbus CRC for the given byte array.
    Polynomial: 0x8005 (reversed: 0xA001)
    Initial value: 0xFFFF
    """
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


class CommandType(str, Enum):
    """GSP Command Types."""
    GET = "get"
    SET = "set"
    PUS = "pus"


class GoStreamSource(int, Enum):
    """Video input sources on Osee GoStream switchers."""
    IN1 = 1
    IN2 = 2
    IN3 = 3
    IN4 = 4
    AUX = 5
    MP = 6  # Media Player


class PipPosition(str, Enum):
    """PiP overlay screen position presets."""
    TOP_LEFT = "top_left"
    TOP_RIGHT = "top_right"
    BOTTOM_LEFT = "bottom_left"
    BOTTOM_RIGHT = "bottom_right"
    CENTER = "center"


class PipSize(str, Enum):
    """PiP overlay size presets."""
    SMALL = "small"     # 1/4 size
    MEDIUM = "medium"   # 1/3 size
    LARGE = "large"     # 1/2 size


@dataclass
class GoStreamCommand:
    """
    Represents a structured Osee GoStream JSON command.
    Example:
        {"id": "pgmIndex", "type": "set", "value": [1]}
    """
    id: str
    type: CommandType = CommandType.SET
    value: Optional[List[Any]] = None

    def to_dict(self) -> dict:
        data: dict = {
            "id": self.id,
            "type": self.type.value if isinstance(self.type, CommandType) else str(self.type),
        }
        if self.value is not None:
            data["value"] = self.value
        return data

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), separators=(",", ":"))

    @classmethod
    def from_dict(cls, data: dict) -> GoStreamCommand:
        cmd_type_str = data.get("type", "set")
        try:
            cmd_type = CommandType(cmd_type_str)
        except ValueError:
            cmd_type = CommandType.SET

        return cls(
            id=str(data.get("id", "")),
            type=cmd_type,
            value=data.get("value", []),
        )

    @classmethod
    def from_json(cls, json_str: str) -> GoStreamCommand:
        data = json.loads(json_str)
        return cls.from_dict(data)


def encode_packet(command: Union[GoStreamCommand, dict]) -> bytes:
    """
    Encode a GoStreamCommand or dictionary into a full binary GoStreamPacket.

    Structure:
      [0..1] Header (0xA6 0xEB)
      [2]    ProtoID (0x00)
      [3..4] Length (uint16 LE) = len(payload) + 2 (includes trailing CRC)
      [5..]  JSON Payload UTF-8
      [..]   CRC-16 Modbus (uint16 LE)
    """
    if isinstance(command, dict):
        command = GoStreamCommand.from_dict(command)

    payload_bytes = command.to_json().encode("utf-8")
    length = len(payload_bytes) + 2  # Total length of data to follow, including CRC

    preamble = HEADER_BYTES + bytes([PROTO_ID]) + struct.pack("<H", length)
    preceding_data = preamble + payload_bytes

    crc = crc16_modbus(preceding_data)
    crc_bytes = struct.pack("<H", crc)

    return preceding_data + crc_bytes


def decode_packet(data: bytes) -> Tuple[Optional[GoStreamCommand], int]:
    """
    Attempt to decode the first GoStreamPacket from a byte stream.

    Returns:
        (GoStreamCommand or None, bytes_consumed)
        - If packet is complete and valid: (command, total_packet_bytes)
        - If data starts with header but is incomplete: (None, 0)
        - If header is not at start: discards leading non-header bytes and returns (None, discarded_count)
    """
    if len(data) < HEADER_SIZE:
        return None, 0

    # Scan for header if not at index 0
    header_idx = data.find(HEADER_BYTES)
    if header_idx == -1:
        # No header found in buffer, consume all except possible last partial byte
        consume = max(0, len(data) - 1)
        return None, consume
    elif header_idx > 0:
        # Discard leading junk bytes before header
        return None, header_idx

    # Header is at index 0. Check if we have enough bytes for length field
    proto_id = data[2]
    length = struct.unpack("<H", data[3:5])[0]
    if length < 2:
        # Invalid length (must at least include 2-byte CRC), skip header
        return None, len(HEADER_BYTES)

    total_expected = HEADER_SIZE + length
    if len(data) < total_expected:
        # Incomplete packet, wait for more data from socket
        return None, 0

    # Extract payload and CRC
    payload_end = total_expected - 2
    payload_bytes = data[HEADER_SIZE:payload_end]
    expected_crc = struct.unpack("<H", data[payload_end:total_expected])[0]

    # Verify CRC (support CRC calculated over all preceding bytes or payload)
    calc_full_crc = crc16_modbus(data[:payload_end])
    calc_payload_crc = crc16_modbus(payload_bytes)

    if expected_crc not in (calc_full_crc, calc_payload_crc):
        # Corrupted packet or CRC mismatch, skip header and resume searching
        return None, len(HEADER_BYTES)

    try:
        json_str = payload_bytes.decode("utf-8")
        cmd = GoStreamCommand.from_json(json_str)
        return cmd, total_expected
    except Exception:
        # Invalid JSON, discard this packet
        return None, total_expected


class PacketStreamBuffer:
    """
    Accumulator buffer for incoming TCP byte streams.
    Extracts complete GoStreamCommand objects sequentially.
    """

    def __init__(self):
        self._buffer = bytearray()

    def feed(self, chunk: bytes):
        """Append incoming network bytes to the stream buffer."""
        self._buffer.extend(chunk)

    def extract_packets(self) -> List[GoStreamCommand]:
        """Extract and return all complete commands available in the buffer."""
        packets: List[GoStreamCommand] = []
        while len(self._buffer) >= HEADER_SIZE:
            cmd, consumed = decode_packet(bytes(self._buffer))
            if consumed > 0:
                del self._buffer[:consumed]
                if cmd is not None:
                    packets.append(cmd)
            else:
                # Need more bytes
                break
        return packets
