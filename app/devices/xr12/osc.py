"""
Pure-Python Open Sound Control (OSC 1.0) binary packet encoder and decoder.
No external dependencies required.
Handles OSC messages and bundles with standard types: float, int, string, blob.
"""

import struct
from typing import Any, List, Tuple, Union


def _pad4(length: int) -> int:
    """Calculate padding needed to align to 4 bytes boundary."""
    return (4 - (length % 4)) % 4


def build_osc_message(address: str, *args: Any) -> bytes:
    """
    Encode an OSC address and its arguments into an OSC 1.0 binary message.
    
    Supported argument types:
      - float -> 'f' (32-bit IEEE float, big endian)
      - int -> 'i' (32-bit signed int, big endian)
      - str -> 's' (null-terminated UTF-8, padded to 4 bytes)
      - bytes -> 'b' (4-byte length prefix + data padded to 4 bytes)
    """
    # Address string with null terminator, padded to 4 bytes
    addr_bytes = address.encode("utf-8") + b"\x00"
    addr_bytes += b"\x00" * _pad4(len(addr_bytes))

    tags = ","
    payload = bytearray()

    for arg in args:
        if isinstance(arg, bool):
            # Booleans in X32/X-Air OSC are represented as 32-bit int 0 or 1
            tags += "i"
            payload += struct.pack(">i", 1 if arg else 0)
        elif isinstance(arg, int):
            tags += "i"
            payload += struct.pack(">i", arg)
        elif isinstance(arg, float):
            tags += "f"
            payload += struct.pack(">f", arg)
        elif isinstance(arg, str):
            tags += "s"
            str_bytes = arg.encode("utf-8") + b"\x00"
            str_bytes += b"\x00" * _pad4(len(str_bytes))
            payload += str_bytes
        elif isinstance(arg, (bytes, bytearray)):
            tags += "b"
            blob_len = len(arg)
            blob_bytes = struct.pack(">i", blob_len) + arg
            blob_bytes += b"\x00" * _pad4(len(blob_bytes))
            payload += blob_bytes
        else:
            raise ValueError(f"Unsupported OSC argument type: {type(arg)}")

    tag_bytes = tags.encode("ascii") + b"\x00"
    tag_bytes += b"\x00" * _pad4(len(tag_bytes))

    return addr_bytes + tag_bytes + bytes(payload)


def parse_osc_message(data: bytes) -> Tuple[str, List[Any]]:
    """
    Parse a raw OSC binary packet into (address, [args]).
    Returns ("", []) if packet is invalid or unparseable.
    """
    if len(data) < 4:
        return "", []

    # Check if packet is a bundle
    if data.startswith(b"#bundle\x00"):
        # We can unpack elements inside bundle
        # Bundle layout: "#bundle\x00" (8 bytes), timetag (8 bytes), elements: [size (4 bytes), data...]
        messages = []
        offset = 16
        while offset + 4 <= len(data):
            elem_len = struct.unpack(">i", data[offset : offset + 4])[0]
            offset += 4
            if offset + elem_len > len(data):
                break
            elem_data = data[offset : offset + elem_len]
            offset += elem_len
            parsed_addr, parsed_args = parse_osc_message(elem_data)
            if parsed_addr:
                messages.append((parsed_addr, parsed_args))
        # Return first message if bundle or empty
        if messages:
            return messages[0]
        return "", []

    idx = 0
    # Find end of address
    null_idx = data.find(b"\x00", idx)
    if null_idx == -1:
        return "", []

    try:
        address = data[idx:null_idx].decode("ascii", errors="replace")
    except Exception:
        return "", []

    # Address is padded to 4 bytes boundary
    idx = (null_idx + 4) & ~3
    if idx >= len(data):
        return address, []

    # Next should be type tag string starting with ','
    if data[idx : idx + 1] != b",":
        # No type tags (query or raw address)
        return address, []

    type_null_idx = data.find(b"\x00", idx)
    if type_null_idx == -1:
        return address, []

    tags = data[idx:type_null_idx].decode("ascii", errors="replace")[1:]  # strip ','
    idx = (type_null_idx + 4) & ~3

    args: List[Any] = []
    for tag in tags:
        if tag == "f":
            if idx + 4 > len(data):
                break
            val = struct.unpack(">f", data[idx : idx + 4])[0]
            args.append(float(val))
            idx += 4
        elif tag == "i":
            if idx + 4 > len(data):
                break
            val = struct.unpack(">i", data[idx : idx + 4])[0]
            args.append(int(val))
            idx += 4
        elif tag == "s":
            s_null = data.find(b"\x00", idx)
            if s_null == -1:
                break
            s_val = data[idx:s_null].decode("utf-8", errors="replace")
            idx = (s_null + 4) & ~3
            args.append(s_val)
        elif tag == "b":
            if idx + 4 > len(data):
                break
            blob_len = struct.unpack(">i", data[idx : idx + 4])[0]
            idx += 4
            b_val = data[idx : idx + blob_len]
            idx = (idx + blob_len + 3) & ~3
            args.append(b_val)
        elif tag == "T":
            args.append(True)
        elif tag == "F":
            args.append(False)
        elif tag == "N":
            args.append(None)
        else:
            # Unknown tag, abort parsing further args
            break

    return address, args


# --- Behringer X-Air Audio dB Conversion Math ---

def fader_to_db(f: float) -> float:
    """
    Convert normalized fader value [0.0, 1.0] to decibels (dB)
    according to Behringer X32 / X-Air non-linear curve.
    
    0.0     -> -oo dB (returns -90.0 for display / -inf)
    0.0625  -> -60.0 dB
    0.25    -> -30.0 dB
    0.50    -> -10.0 dB
    0.75    -> 0.0 dB (Unity Gain)
    1.00    -> +10.0 dB
    """
    f = max(0.0, min(1.0, float(f)))
    if f <= 0.0:
        return -90.0
    elif f < 0.0625:
        return round(f * 480.0 - 90.0, 1)
    elif f < 0.25:
        return round(f * 160.0 - 70.0, 1)
    elif f < 0.5:
        return round(f * 80.0 - 50.0, 1)
    else:
        return round(f * 40.0 - 30.0, 1)


def db_to_fader(db: float) -> float:
    """
    Convert decibels (dB) to normalized fader value [0.0, 1.0]
    according to Behringer X32 / X-Air curve.
    """
    if db <= -90.0 or db == -float("inf"):
        return 0.0
    elif db < -60.0:
        return max(0.0, min(1.0, (db + 90.0) / 480.0))
    elif db < -30.0:
        return max(0.0, min(1.0, (db + 70.0) / 160.0))
    elif db < -10.0:
        return max(0.0, min(1.0, (db + 50.0) / 80.0))
    elif db <= 10.0:
        return max(0.0, min(1.0, (db + 30.0) / 40.0))
    else:
        return 1.0


def format_db(db: float) -> str:
    """Format dB float nicely for UI display (e.g. '+3.5 dB', '0.0 dB', '-oo dB')."""
    if db == -float("inf") or db <= -90.0:
        return "-∞ dB"
    if db > 0.0:
        return f"+{db:.1f} dB"
    return f"{db:.1f} dB"
