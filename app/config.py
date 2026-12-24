import json
import os
import secrets
import sys
from pathlib import Path

# Base directories (PyInstaller-safe)
# BUNDLE_DIR holds read-only bundled assets (templates, static, hymn)
# BASE_DIR holds external/writable files (config.json, credentials.json, tokens)
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR)).resolve()
else:
    BASE_DIR = Path(__file__).resolve().parent.parent  # /Projects/AudioControl
    BUNDLE_DIR = BASE_DIR

NEWHYMN_DIR = (BASE_DIR / "hymn") if (BASE_DIR / "hymn").exists() else (BUNDLE_DIR / "hymn")
CONFIG_PATH = BASE_DIR / "config.json"
DEFAULT_LYRICS_DIR = "../lyrics"


DEFAULT_XR12 = {
    "ip": "192.168.1.44",
    "port": 10024,
    "mock_mode": False,
}
DEFAULT_GOSTREAM = {
    "ip": "192.168.1.72",
    "port": 19010,
    "mock_mode": False,
}


def resolve_lyrics_dir(raw_path: str) -> Path:
    """Resolve lyrics directory (absolute path, or relative to BASE_DIR)."""
    p = Path(raw_path).expanduser()
    if not p.is_absolute():
        p = BASE_DIR / p
    return p.resolve()


def _save_config_file(cfg: dict) -> None:
    """Persist configuration dictionary to config.json."""
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass


def load_config():
    """Load or initialize config.json (PIN, secret key, XR12, GoStream, lyrics_dir)."""
    cfg = {}
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    changed = False
    if not cfg.get("pin"):
        cfg["pin"] = f"{secrets.randbelow(10000):04d}"
        changed = True
    if not cfg.get("secret_key"):
        cfg["secret_key"] = secrets.token_hex(32)
        changed = True
    if not cfg.get("lyrics_dir"):
        cfg["lyrics_dir"] = DEFAULT_LYRICS_DIR
        changed = True

    for key, defaults in (("xr12", DEFAULT_XR12), ("gostream", DEFAULT_GOSTREAM)):
        section = cfg.get(key)
        if not isinstance(section, dict):
            cfg[key] = dict(defaults)
            changed = True
        else:
            for field_name, default_val in defaults.items():
                if field_name not in section:
                    section[field_name] = default_val
                    changed = True

    if changed:
        _save_config_file(cfg)
    return cfg


def save_device_config(section: str, ip: str, port: int, mock_mode: bool) -> None:
    """Update and persist XR12 or GoStream connection settings in config.json."""
    APP_CONFIG[section] = {
        "ip": str(ip),
        "port": int(port),
        "mock_mode": bool(mock_mode),
    }
    _save_config_file(APP_CONFIG)


APP_CONFIG = load_config()

# Lyrics Directory (env var overrides config.json)
LYRICS_DIR = resolve_lyrics_dir(
    os.getenv("LYRICS_DIR") or str(APP_CONFIG.get("lyrics_dir", DEFAULT_LYRICS_DIR))
)

# XR12 Mixer Configuration (env vars override config.json)
_xr12_cfg = APP_CONFIG.get("xr12", DEFAULT_XR12)
XR12_IP = os.getenv("XR12_IP", str(_xr12_cfg.get("ip", DEFAULT_XR12["ip"])))
XR12_PORT = int(os.getenv("XR12_PORT", str(_xr12_cfg.get("port", DEFAULT_XR12["port"]))))
XR12_MOCK = (
    os.getenv("XR12_MOCK").lower() in ("true", "1", "yes")
    if os.getenv("XR12_MOCK") is not None
    else bool(_xr12_cfg.get("mock_mode", DEFAULT_XR12["mock_mode"]))
)

# Osee GoStream Switcher Configuration (env vars override config.json)
_gs_cfg = APP_CONFIG.get("gostream", DEFAULT_GOSTREAM)
GOSTREAM_IP = os.getenv("GOSTREAM_IP", str(_gs_cfg.get("ip", DEFAULT_GOSTREAM["ip"])))
GOSTREAM_PORT = int(os.getenv("GOSTREAM_PORT", str(_gs_cfg.get("port", DEFAULT_GOSTREAM["port"]))))
GOSTREAM_MOCK = (
    os.getenv("GOSTREAM_MOCK").lower() in ("true", "1", "yes")
    if os.getenv("GOSTREAM_MOCK") is not None
    else bool(_gs_cfg.get("mock_mode", DEFAULT_GOSTREAM["mock_mode"]))
)

# Web Server Configuration - Default port 5050
WEB_HOST = os.getenv("WEB_HOST", "0.0.0.0")
WEB_PORT = int(os.getenv("WEB_PORT", "5050"))
NUM_CHANNELS = 6
