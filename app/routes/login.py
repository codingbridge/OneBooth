"""PIN login page and form."""

import logging
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app import auth

logger = logging.getLogger("AudioControl")
router = APIRouter()


@router.get("/login", response_class=HTMLResponse)
async def get_login(next: str = "/"):
    return HTMLResponse(auth.login_page(auth.safe_next(next)))


@router.post("/login")
async def post_login(request: Request):
    form = parse_qs((await request.body()).decode("utf-8", "replace"))
    pin = (form.get("pin") or [""])[0]
    next_path = auth.safe_next((form.get("next") or ["/"])[0])
    ip = request.client.host if request.client else "unknown"

    if not auth.origin_allowed(request):
        return HTMLResponse(auth.login_page(next_path, "Cross-origin login refused"), status_code=403)
    wait = auth.lockout_remaining(ip)
    if wait:
        return HTMLResponse(
            auth.login_page(next_path, f"尝试次数过多，请 {wait} 秒后再试 / Too many attempts, wait {wait}s"),
            status_code=429,
        )
    if not auth.check_pin(ip, pin):
        logger.warning(f"Failed PIN login from {ip}")
        return HTMLResponse(auth.login_page(next_path, "PIN 错误 / Wrong PIN"), status_code=401)

    resp = RedirectResponse(next_path, status_code=303)
    resp.set_cookie(
        auth.COOKIE_NAME,
        auth.session_token(),
        max_age=auth.COOKIE_MAX_AGE,
        httponly=True,
        samesite="strict",
    )
    return resp
