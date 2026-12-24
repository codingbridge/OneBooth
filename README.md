# OneBooth

One web console for the church AV booth. From the booth PC, an iPad or a phone on the same network you can:

- run the **Behringer XR12** mixer (6 channels plus Main LR);
- switch the **Osee GoStream** video switcher and start or stop the live stream;
- download this week's **PowerPoint** from Google Drive and move through the slides;
- put **hymn lyrics** on the projector and scroll them.

Every open console stays in sync. A change made on the iPad shows up on the booth PC immediately, and the other way round.

---

## Contents

- [Quick start](#quick-start)
- [Using the console](#using-the-console)
- [Pages](#pages)
- [Setting up the booth PC](#setting-up-the-booth-pc)
- [Configuration](#configuration)
- [PIN login](#pin-login)
- [Troubleshooting](#troubleshooting)
- [For developers](#for-developers)

---

## Quick start

```bash
pip install -r requirements.txt
python run.py
```

The server starts on port **5050** and prints the addresses to open:

- On the booth PC: <http://localhost:5050>
- On an iPad or phone on the same network: `http://<booth PC IP>:5050`. The startup banner shows this address as "LAN (iPad/iOS)".

The first time each browser opens the console, it asks for the **PIN**. The PIN is printed in the server log at startup (`Console PIN: ...`) and stored as `pin` in `config.json`. See [PIN login](#pin-login).

To try the console without any hardware, run the mixer and switcher in mock mode:

```bash
# Windows PowerShell
$env:XR12_MOCK="true"; $env:GOSTREAM_MOCK="true"; python run.py
# macOS / Linux
XR12_MOCK=true GOSTREAM_MOCK=true python run.py
```

---

## Using the console

The top bar has three tabs: **XR12** (mixer), **GOSTREAM** (video switcher), and the **HYMN: ###** badge, which opens the PPT and hymn controls and shows the hymn currently on screen.

### XR12 mixer

| Control | What it does |
| :--- | :--- |
| **Main LR fader** | Overall volume to the room. Marks at −5, 0 and +5 dB. |
| **Speaker button** (Main) | Mutes the room. Shows a crossed-out speaker on red while muted. |
| **Mic button** (each channel) | Mutes that channel. Shows a crossed-out mic on red while muted. |
| **Channel fader** | Channel level. Drag it, or use the mouse wheel for fine steps. |
| **GAIN knob** | Preamp gain. Drag up or down. |
| **48V** | Phantom power for condenser mics. |
| **Channel name** | Tap to rename. The name is saved on the mixer. |
| **Status badge** (CONNECTING / connected) | Opens the mixer IP settings. |
| **Synchronize XR12** | Reloads every value from the mixer. |

On phones, each channel's fader has its own full-width line under the buttons.

### GoStream switcher

| Control | What it does |
| :--- | :--- |
| **CAM 1 / CAM 2** | Cuts the program output to that camera. |
| **PiP** on/off, position, size | Picture-in-picture overlay. The overlay automatically shows the camera that is *not* on program. |
| **STREAM** beacon | Starts the live stream. Stopping a live stream asks for confirmation first. The timer shows how long it has been live. |
| **Status badge** | Opens the switcher IP settings. |

### PPT and hymns (HYMN badge)

| Control | What it does |
| :--- | :--- |
| **下载** (Download) | Downloads this week's slides from Google Drive and opens them as a slide show. See [Google Drive download](#google-drive-ppt-download). |
| **PPT / 诗歌** | Switches the projector between the PowerPoint slide show and the hymn display. Opens the hymn display if it isn't open yet. |
| **关闭进程** (Close processes) | Force-closes PowerPoint and Chrome on the booth PC, after a confirmation. |
| **第一张 / 上一张 / 下一张 / 最后一张** | First / previous / next / last slide. |
| **Hymn number + keypad** | Sends a hymn to the projector. Numbers without a lyrics file are refused, with a message. |
| **901 聚会 · 902 读经 · 903 擘饼 · 905 信息** | Preset hymn numbers. |
| **⏫ ↑ ↓ ⏬** | Scrolls the lyrics. Hold ↑ or ↓ to scroll continuously. |
| **History** | Recently used hymn numbers. Tap one to send it again. |

---

## Pages

| URL | For | PIN needed |
| :--- | :--- | :--- |
| `/` | The main console (mixer, switcher, PPT, hymns) | Yes |
| `/hymn/control.html` | A simpler hymn remote (keypad, presets, scrolling, PPT buttons) | Yes |
| `/hymn/main.html` | Hymn remote next to a preview of the book or projector view | Yes |
| `/hymn/display.html` | **The projector screen.** The booth PC opens it in Chrome kiosk mode. | No |
| `/hymn/book.html` | The current hymn in book layout | No |
| `/hymn/hymn.html`, `/hymn/lyrics-title.html` | The current hymn's title only (two styles) | No |
| `/docs` | Interactive API documentation | Read: no. Commands: yes |

---

## Setting up the booth PC

### Requirements

- **Windows** for the PowerPoint, window-switching and close-process features. The mixer, switcher and hymn pages also work on macOS and Linux.
- **Python 3.10+**
- **Microsoft PowerPoint** and **Google Chrome**
- Python packages: `pip install -r requirements.txt`

### Mixer (Behringer XR12)

The XR12 has three network modes, set with the switch on its front panel:

| Mode | Mixer IP | How to connect |
| :--- | :--- | :--- |
| **Access Point** | `192.168.1.1` | Join the mixer's own Wi-Fi (`XR12-xx-xx-xx`). |
| **Ethernet** | From your router (DHCP) | Plug the mixer into the router. Look up its IP in the router or in X-Air Edit. |
| **Wi-Fi client** | From your Wi-Fi (DHCP) | The mixer joins the venue Wi-Fi. Look up its IP the same way. |

Enter the IP by tapping the mixer's status badge in the console. It is saved to `config.json`. The default is `192.168.1.44`, port `10024`.

### Video switcher (Osee GoStream)

Enter the switcher's IP the same way, by tapping the status badge on the GOSTREAM tab. The default is `192.168.1.72`, port `19010`.

### Lyrics files

The projector shows `hymn<number>.html` files from the lyrics folder, for example `hymn902.html` or `hymn185B.html`. The default folder is `../lyrics`, next to the OneBooth folder (for example `C:\apps\lyrics` when OneBooth is in `C:\apps\OneBooth`). Change it with `lyrics_dir` in `config.json` or the `LYRICS_DIR` environment variable. Only numbers that have a file can be selected.

### Google Drive PPT download

**下载** (Download) runs a separate program that:

1. closes Chrome (this includes the hymn display);
2. downloads `hymn902.html` and `hymn905.html` from the Drive folder and copies them into the lyrics folder;
3. downloads the newest `.pptx` in the Drive folder whose name contains `chin`, `chinese` or `chn`. If there is none, it downloads the newest matching `.pdf` and converts it to `.pptx`;
4. saves it to `C:\Apps\WeeklyPPT` and opens it as a PowerPoint slide show.

It refuses to start while PowerPoint is open, so close the old slides first.

**One-time setup:**

1. Put `credentials.json` (a Google OAuth client for a desktop app, with Drive read-only access) in the OneBooth folder.
2. Press **下载** once **at the booth PC**. A browser opens for the Google sign-in. Afterwards the sign-in is saved as `token_chn.pickle` in the same folder, and later downloads don't ask again.

Keep `credentials.json` and `token_*.pickle` private. They are in `.gitignore`.

---

## Configuration

Settings live in **`config.json`** in the OneBooth folder. It is created on first run and is not committed to git (it holds the PIN).

```json
{
  "pin": "4821",
  "secret_key": "<generated>",
  "lyrics_dir": "../lyrics",
  "xr12":     { "ip": "192.168.1.44", "port": 10024, "mock_mode": false },
  "gostream": { "ip": "192.168.1.72", "port": 19010, "mock_mode": false }
}
```

| Key | Meaning |
| :--- | :--- |
| `pin` | Console PIN. Generated on first run. Change it and restart to log out every device. |
| `secret_key` | Signs the login cookie. Generated on first run. Leave it alone. |
| `lyrics_dir` | Lyrics folder, absolute or relative to the OneBooth folder. |
| `xr12`, `gostream` | Device address and mock mode. Also set from the console's settings dialogs. |

Optional keys for the Drive download:

| Key | Default |
| :--- | :--- |
| `drive_folder_id` | The church's weekly folder |
| `keywords` | `["chin", "chinese", "chn"]` (Drive matches the start of words in file names) |
| `download_folder` | `C:\Apps\WeeklyPPT` |
| `hymn_files` | `["hymn902.html", "hymn905.html"]` |

**Environment variables** override `config.json`:

| Variable | Default |
| :--- | :--- |
| `WEB_PORT` / `WEB_HOST` | `5050` / `0.0.0.0` (all network interfaces) |
| `XR12_IP`, `XR12_PORT`, `XR12_MOCK` | from `config.json` |
| `GOSTREAM_IP`, `GOSTREAM_PORT`, `GOSTREAM_MOCK` | from `config.json` |
| `LYRICS_DIR` | from `config.json` |

---

## PIN login

OneBooth is meant for the church's local network, and the PIN keeps it under the booth team's control there.

- `/`, `/hymn/control.html` and `/hymn/main.html` ask for the PIN once per browser. The login lasts a year.
- Every command that changes something (mixer, switcher, PPT, hymns) needs that login. Pages that only show things, like the projector display, lyrics and title pages, work without it.
- After 5 wrong PINs, that device has to wait 60 seconds before trying again.
- To log out every device, change `pin` in `config.json` and restart the server.
- Other websites can't send commands through a logged-in browser. The login cookie is never sent with requests from other sites, and the server checks where commands come from.

---

## Troubleshooting

| Problem | What to check |
| :--- | :--- |
| Mixer badge stays **CONNECTING** | The mixer's IP (tap the badge), and that the booth PC is on the same network as the mixer. |
| "GoStream offline" message | The switcher's IP on the GOSTREAM tab. |
| Every button asks for the PIN again | The PIN was changed. Log in with the new one from `config.json` or the server log. |
| **下载** says to close PowerPoint | Close PowerPoint, or press **关闭进程**, then try again. |
| **下载** opens a Google sign-in page | Expected the first time, or if the saved sign-in expired. Sign in at the booth PC. |
| A hymn number is refused | There is no `hymn<number>.html` in the lyrics folder. |
| **PPT / 诗歌** doesn't find the hymn display | It looks for a Chrome window titled "Hymn Projector Display" (`hymn/display.html`). Keep that title if you edit the page. |

---

## For developers

### Project layout

```text
OneBooth/
├── run.py                  # Starts the server; `run.py --download-ppt` runs the Drive download
├── app/
│   ├── main.py             # FastAPI app: middleware, routers, static files
│   ├── config.py           # config.json, environment variables, folders
│   ├── auth.py             # PIN login and session cookie
│   ├── state.py            # Shared XR12 / GoStream clients and WebSocket broadcast
│   ├── models.py           # Pydantic models for the mixer API
│   ├── routes/             # login, pages, hymn, ppt, mixer, gostream, ws (WebSocket)
│   ├── devices/
│   │   ├── xr12/           # OSC over UDP: client.py, osc.py
│   │   └── gostream/       # GoStream protocol over TCP: client.py, protocol.py
│   ├── services/
│   │   ├── hymn_service.py # Current hymn, scroll events, history
│   │   ├── ppt_service.py  # PowerPoint and window control (Windows)
│   │   └── ppt_download.py # Google Drive download (runs as its own process)
│   ├── templates/index.html
│   └── static/             # css/style.css, js/app.js
├── hymn/                   # Hymn pages served at /hymn
└── tests/                  # pytest suite; shared fixtures in conftest.py
```

### Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The tests run without hardware. They cover OSC encoding and dB math, the mixer, hymn, PPT and GoStream routes, the GoStream client, PIN login, WebSocket sync and the Drive download's file-name handling.

### API

Everything the console does is also available over HTTP and WebSocket. The full, interactive list is at **`/docs`**. Commands (`POST`) need the PIN login cookie.

| Area | Endpoints |
| :--- | :--- |
| Mixer | `GET /api/state`, `GET /api/status`, `POST /api/channel/{1-6}/fader\|gain\|mute\|toggle-mute\|phantom\|toggle-phantom`, `POST /api/main/fader\|mute\|toggle-mute`, `POST /api/mutes/mute-all-mics\|unmute-all-mics`, `POST /api/connect`, `POST /api/sync` |
| GoStream | `GET /api/gostream/status`, `POST /api/gostream/pgm/{src}\|pvw/{src}\|cut\|auto\|ftb`, `POST /api/gostream/stream/start\|stop\|toggle`, `POST /api/gostream/pip/toggle\|source/{src}\|position/{pos}\|size/{size}`, `POST /api/gostream/settings` |
| Hymns | `GET /api/hymns`, `GET /api/history`, `GET /api/hymn/state`, `POST /api/hymn` (`num`), `POST /api/scroll` (`direction`: `up` `down` `top` `bottom` `hold-up` `hold-down` `stop`) |
| PPT / windows | `POST /action/{name}`: `download_ppt`, `display_hymn`, `goto_ppt`, `toggle_ppt_hymn`, `ppt_first`, `ppt_previous`, `ppt_next`, `ppt_last`, `kill_tasks` |
| Live updates | WebSocket `/ws`: sends the full state on connect, then every change. Logged-in clients can send the same commands as JSON `{"action": ...}`. |

### Packaging as a Windows installer

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Version 1.0.0
```

The script creates its own virtual environment (`.build-venv`), builds `dist\OneBooth\OneBooth.exe` with PyInstaller (`packaging/OneBooth.spec`), then builds `dist\OneBooth-Setup-1.0.0.exe` with [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`packaging/OneBooth.iss`). Install Inno Setup first with `winget install JRSoftware.InnoSetup`.

The installer is for 64-bit Windows 10 or 11 and asks for administrator rights. It:

- installs to `C:\Apps\OneBooth`, so the default lyrics folder is `C:\Apps\lyrics`;
- lets every user write to that folder, because `config.json` and the Google sign-in are saved there;
- adds a Windows Firewall rule so iPads and phones can connect;
- adds Start menu and desktop shortcuts, and optionally starts OneBooth when Windows starts.

Python doesn't need to be installed on the booth PC. When the app runs as an `.exe`, `config.json`, `credentials.json` and `token_*.pickle` are read from the folder that holds the `.exe`, and a `hymn/` folder placed next to the `.exe` is used instead of the bundled copy. Uninstalling leaves `config.json` and the sign-in files in place.
