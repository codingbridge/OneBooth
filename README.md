# TCAT Audio & Media Control Web Application (Behringer XR12 + PPT + Hymns)

A modern, responsive, high-performance unified console to control the **Behringer XR12 Digital Mixer**, **PowerPoint Presentations**, and **Hymnary Lyrics Projection**, built with **Python FastAPI**, **WebSockets**, and **Open Sound Control (OSC)** over UDP.

Designed for church AV sound and media operators to manage audio channels, flip presentation slides, and project hymn lyrics simultaneously from any desktop, tablet (iPad), or smartphone on port **5050**.

---

## Features

### 🎚 1. XR12 Audio Mixing Console
- **Main Volume on Top**: Master LR fader and `MUTE` button with calibrated `+5`, `0`, and `-5` reference marks.
- **Channels 1 to 6 Clean Layout**: Rotary Gain Knobs, calibrated fader marks, and dedicated `MUTE` buttons.
- **Switchable Views**: One-tap toggle between **Horizontal Columns** or **Stacked Rows**.
- **Bidirectional WebSocket Sync**: Fader and mute adjustments sync across all open browser windows and the physical mixer in real time.

### 📑 2. PowerPoint & Window Automation (Option A Tab)
- **Auto-Download PPT**: Downloads the latest `.pptx` or `.pdf` from Google Drive and launches PowerPoint slideshow.
- **One-Tap Window Switching**: Switch immediately to PowerPoint or Chrome Kiosk hymn projection.
- **Slide Navigation**: First, Previous, Next, and Last slide controls via Windows COM or keystrokes.
- **Emergency Process Termination**: Close PowerPoint and Chrome projection cleanly with one tap.

### 🎵 3. Hymnary Remote & Lyrics Projection
- **Real-Time WebSocket Sync**: Instant hymn number updates and smooth scrolling (`top`, `up`, `down`, `bottom`, and continuous hold).
- **Fast Numeric Keypad & Presets**: Dedicated buttons for `901 聚会`, `902 读经`, `903 擘饼`, and `905 信息`.
- **Projection Screen (`/hymn/display.html`)**: Connects over WebSocket for zero-latency lyrics display with automated polling fallback.
- **Recent History**: Quick-recall tags for recently used hymns.

---

## Quick Start

### 1. Requirements

- Python 3.10+
- Dependencies in `requirements.txt`

### 2. Run the Application

```bash
# Launch unified console on port 5050
python3 run.py
```

Or using Uvicorn directly:
```bash
uvicorn app.main:app --host 0.0.0.0 --port 5050
```

Open your browser at:
- **Web UI**: [http://localhost:5050](http://localhost:5050)
- **Hymn Projection Display**: [http://localhost:5050/hymn/display.html](http://localhost:5050/hymn/display.html)
- **Interactive REST API Docs (Swagger)**: [http://localhost:5050/docs](http://localhost:5050/docs)

To access the controller from an **iPad, tablet, or smartphone** on the same Wi-Fi, open:
`http://<YOUR_COMPUTER_LOCAL_IP>:5050` (e.g. `http://192.168.1.50:5050`).

### 3. Console PIN

The control pages (`/`, `/hymn/main.html`, `/hymn/control.html`) ask for a PIN once per browser. Every command that changes something (mixer, PPT, hymn, GoStream) needs that login. The PIN is the `pin` value in `config.json`. It is generated on first run and printed in the server log at startup.

- The projector display (`/hymn/display.html`), lyrics pages and read-only state endpoints work without a login.
- To log out every device, change `pin` in `config.json` and restart.
- After 5 wrong PINs, that device must wait 60 seconds before trying again.
- Requests from other websites are refused. The session cookie is `SameSite=Strict`, and write requests and `/ws` check the `Origin` header.

---

## Connecting to Your Behringer XR12

The Behringer XR12 operates in 3 networking modes (switch on the front panel):

| Network Mode | XR12 IP Address | How to Connect |
| :--- | :--- | :--- |
| **Access Point (AP)** | `192.168.1.1` (default) | Connect your computer/tablet to the mixer's Wi-Fi network (e.g. `XR12-xx-xx-xx`). In the web app, set IP to `192.168.1.1`. |
| **Ethernet** | Configured by your router (DHCP) | Plug XR12 into your router via Ethernet. Find its assigned IP from your router or X-Air Edit, then enter that IP in the web app. |
| **Wi-Fi Client** | Configured by venue Wi-Fi (DHCP) | Mixer connects as a client to your venue's Wi-Fi router. Enter the assigned IP in the web app. |

### Configuring the Mixer IP in the App
Click the **`IP CONFIG`** button (or the status indicator badge) in the top bar of the web interface to enter your mixer's IP address and switch between **Real XR12 Hardware** or **Virtual Demo** mode.

Alternatively, pass environment variables when starting:
```bash
XR12_IP="192.168.1.1" XR12_PORT="10024" python3 run.py
```

To run in simulator/mock mode without hardware:
```bash
XR12_MOCK="true" python3 run.py
```

---

## Project Structure

```text
AudioControl/
├── app/
│   ├── config.py         # Network & mixer configuration
│   ├── auth.py           # PIN login and session cookie
│   ├── models.py         # Pydantic schemas (ChannelState, MainState, etc.)
│   ├── main.py           # FastAPI app: middleware, routers, static mounts
│   ├── state.py          # XR12 & GoStream client instances, WebSocket broadcast
│   ├── routes/           # One module per area: login, pages, hymn, ppt, mixer, gostream, ws
│   ├── devices/          # Network drivers for the booth hardware
│   │   ├── xr12/
│   │   │   ├── client.py   # XR12 asyncio UDP transport, keepalive & state controller
│   │   │   └── osc.py      # Pure-Python OSC 1.0 packet encoder/decoder & dB math
│   │   └── gostream/
│   │       ├── client.py   # Osee GoStream async TCP client & state tracking
│   │       └── protocol.py # GoStream Protocol (GSP) packet encoding/decoding
│   ├── services/
│   │   ├── hymn_service.py # Hymn selection, scroll events & history
│   │   ├── ppt_service.py  # PowerPoint / window control on the booth PC
│   │   └── ppt_download.py # Weekly PPT + hymn download from Google Drive (own process)
│   ├── static/
│   │   ├── css/style.css # Professional dark console styling
│   │   └── js/app.js     # Touch-friendly faders, WebSocket client & UI sync
│   └── templates/
│       └── index.html    # Mixing console HTML5 user interface
├── hymn/                 # Hymn control & projector pages, served at /hymn
├── tests/                # pytest suite (shared fixtures in conftest.py)
├── requirements.txt      # Python dependencies
├── requirements-dev.txt  # + test dependencies
├── pytest.ini
├── run.py                # Server launcher (run.py --download-ppt runs the Drive download)
└── README.md             # Documentation
```

---

## REST API Overview

In addition to WebSockets, all mixer functions can be controlled via standard HTTP REST API endpoints:

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/state` | Returns complete mixer state snapshot (channels 1-8, main LR, status). |
| `GET` | `/api/status` | Returns mixer connection and heartbeat status. |
| `POST` | `/api/channel/{id}/fader?value=0.75` | Set channel fader (value: `0.0` to `1.0`). |
| `POST` | `/api/channel/{id}/mute?mute=true` | Set channel mute (`true` or `false`). |
| `POST` | `/api/channel/{id}/toggle-mute` | Toggle channel mute. |
| `POST` | `/api/channel/{id}` | Update channel label name, fader, or mute. |
| `POST` | `/api/main/fader?value=0.75` | Set Main Stereo LR fader (value: `0.0` to `1.0`). |
| `POST` | `/api/main/mute?mute=true` | Set Main Stereo LR mute (`true` or `false`). |
| `POST` | `/api/main/toggle-mute` | Toggle Main Stereo LR mute. |
| `POST` | `/api/mutes/mute-all-mics` | Emergency mute mic channels 1 to 8. |
| `POST` | `/api/mutes/unmute-all-mics` | Unmute mic channels 1 to 8. |
| `POST` | `/api/connect` | Switch mixer IP, port, or toggle Virtual mode. |
| `POST` | `/api/sync` | Re-query all channels from physical hardware. |

Interactive API documentation with live execution is available at:
`http://localhost:8000/docs`

---

## Running Automated Tests

Install the test dependencies, then run the test suite:
```bash
pip install -r requirements-dev.txt
python3 -m pytest
```
Tests cover OSC encoding and dB math, the mixer, hymn, PPT and GoStream routes, PIN login, WebSocket sync, and the Drive download's file-name handling.
