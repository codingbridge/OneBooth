"""PIN login for the control console.

The operator enters the PIN from config.json once per browser. The server then sets
an HttpOnly, SameSite=Strict cookie holding an HMAC of the PIN keyed with the
config's secret_key, so:

- sessions survive server restarts, and changing the PIN in config.json logs
  everyone out;
- other websites cannot drive the booth through the operator's browser, because
  a SameSite=Strict cookie is never sent with cross-site requests and the
  WebSocket also checks the Origin header.

Read-only pages and endpoints (projector display, lyrics, state polling) stay
open so the kiosk display works without logging in.
"""

import hashlib
import hmac
import html
import time
from typing import Dict, Optional
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection

from app.config import APP_CONFIG

COOKIE_NAME = "onebooth_session"
COOKIE_MAX_AGE = 365 * 24 * 3600

# Brute-force protection: a 4-digit PIN only has 10,000 values.
MAX_FAILURES = 5
LOCKOUT_SECONDS = 60

# Pages that need a login. Everything else read-only stays open.
PROTECTED_PAGES = {"/", "/hymn/", "/hymn/main.html", "/hymn/control.html"}

_failures: Dict[str, list] = {}  # ip -> [failure_count, locked_until]


def _pin() -> str:
    return str(APP_CONFIG.get("pin", ""))


def session_token() -> str:
    key = str(APP_CONFIG.get("secret_key", "")).encode()
    return hmac.new(key, f"session:{_pin()}".encode(), hashlib.sha256).hexdigest()


def is_authenticated(conn: HTTPConnection) -> bool:
    cookie = conn.cookies.get(COOKIE_NAME)
    return bool(cookie) and hmac.compare_digest(cookie, session_token())


def origin_allowed(conn: HTTPConnection) -> bool:
    """True when there is no Origin header, or it names this same host:port."""
    origin = conn.headers.get("origin")
    if not origin:
        return True
    host = conn.headers.get("host", "")
    return urlsplit(origin).netloc.lower() == host.lower()


def lockout_remaining(ip: str) -> int:
    entry = _failures.get(ip)
    if not entry:
        return 0
    return max(0, int(entry[1] - time.monotonic()))


def check_pin(ip: str, pin: str) -> bool:
    """Compare the PIN and record failures per client IP."""
    ok = bool(_pin()) and hmac.compare_digest(pin.strip().encode(), _pin().encode())
    if ok:
        _failures.pop(ip, None)
        return True
    entry = _failures.setdefault(ip, [0, 0.0])
    entry[0] += 1
    if entry[0] >= MAX_FAILURES:
        entry[0] = 0
        entry[1] = time.monotonic() + LOCKOUT_SECONDS
    return False


def safe_next(target: Optional[str]) -> str:
    """Only allow redirects to local paths."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    return target


def login_page(next_path: str, error: str = "") -> str:
    err_html = f'<p class="err">{html.escape(error)}</p>' if error else ""
    return f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OneBooth Login</title>
<style>
  body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         background:#111; color:#eee; font-family:system-ui,sans-serif; }}
  form {{ background:#1e1e1e; padding:32px; border-radius:12px; width:280px; text-align:center; }}
  h1 {{ font-size:20px; margin:0 0 20px; }}
  input {{ width:100%; box-sizing:border-box; font-size:28px; letter-spacing:8px; text-align:center;
          padding:10px; border-radius:8px; border:1px solid #444; background:#000; color:#fff; }}
  button {{ margin-top:16px; width:100%; padding:12px; font-size:18px; border:0; border-radius:8px;
           background:#2d7ff9; color:#fff; }}
  .err {{ color:#ff6b6b; margin:12px 0 0; }}
</style>
</head>
<body>
<form method="post" action="/login">
  <h1>请输入 PIN / Enter PIN</h1>
  <input type="hidden" name="next" value="{html.escape(next_path)}">
  <input name="pin" type="password" inputmode="numeric" autocomplete="current-password" autofocus required>
  <button type="submit">登录 / Log in</button>
  {err_html}
</form>
</body>
</html>"""
