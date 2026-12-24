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

The top bar has three tabs: **Sound 音響** (XR12 mixer), **Video 影像** (GoStream video switcher), and **Hymn ### 詩歌**, which opens the PPT and hymn controls and shows the hymn currently on screen.

### XR12 mixer

| Control | What it does |
| :--- | :--- |
| **Main volume 總音量** | Overall volume to the room. The **Normal 正常** mark is 0 dB; the small lines are −5 and +5 dB. |
| **ON 開啟 / MUTED 靜音** | Mutes the room or one channel. Red while muted. |
| **Channel fader** | Channel level. Drag it sideways, or use the mouse wheel for fine steps. Tapping the track does nothing, so the volume can't jump. |
| **Refresh 更新** | Reloads every value from the mixer. |
| **Settings 設定** | Microphone sensitivity (preamp gain; drag the knob up or down), 48V phantom power (asks first), and the mixer's IP address. |

The strips are named for how the mixer is wired: channel 1 is Speaker 講員, 2 is Interpreter 翻譯, 3 and 4 are the left and right of Piano 鋼琴, and 5 and 6 the left and right of Computer 電腦. Piano and Computer each have one fader and one mute button that set both sides to the same level. If the wiring changes, edit the names in `app/templates/index.html` and `STRIPS` in `app/static/js/app.js`.

The controls are greyed out while the mixer is not connected.

### GoStream switcher

| Control | What it does |
| :--- | :--- |
| **Speaker 講員** | Shows the main camera (input 1) full screen. |
| **Slides 投影片** | Shows the PPT screen (input 2) full screen. |
| **Speaker + small slides** | Main camera, with the PPT in a corner. |
| **Slides + small speaker** | PPT, with the main camera in a corner. |
| **Start live stream 開始直播** | Starts the live stream. While live it shows the running time and stops the stream. Both ask for confirmation. |
| **Settings 設定** | Corner and size of the small picture, and the switcher's IP address. |

The picture viewers see now has a red border and **ON AIR 播出中**. Tapping it again changes nothing. The buttons are greyed out while the switcher is not connected.

### PPT and hymns (Hymn tab)

| Control | What it does |
| :--- | :--- |
| **Slides 投影片 / Hymn 詩歌** | Puts the PowerPoint slide show or the hymn on the projector. **SHOWING 顯示中** marks the last one chosen here; switching windows by hand on the booth PC is not noticed. |
| **Previous 上一張 / Next 下一張 / First 第一張 / Last 最後一張** | Changes the slide. |
| **Hymn number + keypad** | Sends a hymn to the projector. As you type, the title and first line appear under the number, so you can check it before pressing **Send 送出**. The full words appear in an amber **PREVIEW 預覽** box above the lyrics map. Numbers without a lyrics file can't be sent. |
| **901 聚會 · 902 讀經 · 903 擘餅 · 905 信息** | Preset hymn numbers. |
| **Up 上頁 / Down 下頁 / Top 頂部 / Bottom 底部** | Scrolls the lyrics. Hold Up or Down to scroll continuously. |
| **Lyrics map** | The whole hymn in small text. A green frame, **ON SCREEN 投影中**, marks the lines on the projector. Tap a line to scroll the projector to it. Scrolling the map itself doesn't move the projector. It is on the left on desktops and landscape iPads; elsewhere, **Show lyrics 顯示歌詞** opens it. |
| **Recent 最近** | Recently used hymn numbers. Tap one to send it again. |
| **Before and after the service 聚會前後** | **Download slides 下載投影片** gets this week's slides from Google Drive and opens them (see [Google Drive download](#google-drive-ppt-download)). **Close programs 關閉程式** force-closes PowerPoint and Chrome on the booth PC. Both ask first. |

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

Enter the IP on the **Sound** tab, under **Settings 設定**. It is saved to `config.json`. The default is `192.168.1.44`, port `10024`.

### Video switcher (Osee GoStream)

Enter the switcher's IP on the **Video** tab, under **Settings 設定**. Connect the main camera to input 1 and the PPT screen to input 2. The default is `192.168.1.72`, port `19010`.

### Lyrics files

The projector shows `hymn<number>.html` files from the lyrics folder, for example `hymn902.html` or `hymn185B.html`. The default folder is `../lyrics`, next to the OneBooth folder (for example `C:\apps\lyrics` when OneBooth is in `C:\apps\OneBooth`). Change it with `lyrics_dir` in `config.json` or the `LYRICS_DIR` environment variable. Only numbers that have a file can be selected.

### Google Drive PPT download

**Download slides 下載投影片** runs a separate program that:

1. closes Chrome (this includes the hymn display);
2. downloads `hymn902.html` and `hymn905.html` from the Drive folder and copies them into the lyrics folder;
3. downloads the newest `.pptx` in the Drive folder whose name contains `chin`, `chinese` or `chn`. If there is none, it downloads the newest matching `.pdf` and converts it to `.pptx`;
4. saves it to `C:\Apps\WeeklyPPT` and opens it as a PowerPoint slide show.

It refuses to start while PowerPoint is open, so close the old slides first.

**One-time setup:**

1. Put `credentials.json` (a Google OAuth client for a desktop app, with Drive read-only access) in the OneBooth folder.
2. Press **Download slides 下載投影片** once **at the booth PC**. A browser opens for the Google sign-in. Afterwards the sign-in is saved as `token_chn.pickle` in the same folder, and later downloads don't ask again.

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
| "Video switcher not connected" message | That the switcher is on, and its IP on the Video tab under Settings. |
| Every button asks for the PIN again | The PIN was changed. Log in with the new one from `config.json` or the server log. |
| **Download slides** says to close PowerPoint | Close PowerPoint, or press **Close programs 關閉程式**, then try again. |
| **Download slides** opens a Google sign-in page | Expected the first time, or if the saved sign-in expired. Sign in at the booth PC. |
| A hymn number is refused | There is no `hymn<number>.html` in the lyrics folder. |
| The lyrics map says "Projector not connected 投影未連接" | `/hymn/display.html` isn't open on the booth PC. Tap **Hymn 詩歌**. The same page open on another computer or phone doesn't count. |
| **Hymn 詩歌** doesn't find the hymn display | It looks for a Chrome window titled "Hymn Projector Display" (`hymn/display.html`). Keep that title if you edit the page. |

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
