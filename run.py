#!/usr/bin/env python3
"""
Launcher script for TCAT Audio & Media Control Web Application
(XR12 Mixer + PowerPoint + Hymns + GoStream).
"""

import multiprocessing
import socket
import subprocess
import sys
import uvicorn

from app.config import (
    GOSTREAM_IP,
    GOSTREAM_MOCK,
    GOSTREAM_PORT,
    LYRICS_DIR,
    WEB_HOST,
    WEB_PORT,
    XR12_IP,
    XR12_MOCK,
    XR12_PORT,
)
from app.main import app


def get_local_ip():
    """Detect local LAN IP address."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        try:
            out = subprocess.check_output(["ifconfig"], text=True)
            for line in out.splitlines():
                line = line.strip()
                if line.startswith("inet ") and not line.startswith("inet 127."):
                    return line.split()[1]
        except Exception:
            pass
        return "127.0.0.1"


def main():
    multiprocessing.freeze_support()

    if "--download-ppt" in sys.argv:
        from app.services import ppt_download

        ppt_download.main()
        return

    local_ip = get_local_ip()
    print("=" * 65)
    print("  TCAT Audio & Media Control Server")
    print(f"  Local Access  : http://localhost:{WEB_PORT}")
    print(f"  LAN (iPad/iOS): http://{local_ip}:{WEB_PORT}")
    print(f"  Target Mixer  : {XR12_IP}:{XR12_PORT} (Mock Mode={XR12_MOCK})")
    print(f"  GoStream      : {GOSTREAM_IP}:{GOSTREAM_PORT} (Mock Mode={GOSTREAM_MOCK})")
    print(f"  Lyrics Dir    : {LYRICS_DIR}")
    print("=" * 65)

    uvicorn.run(
        app,
        host=WEB_HOST,
        port=WEB_PORT,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
