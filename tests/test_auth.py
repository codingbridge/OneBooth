"""PIN login, session cookie, and refusing requests from other websites."""

import pytest
from starlette.websockets import WebSocketDisconnect

from app import auth
from conftest import WS_SNAPSHOT_COUNT


@pytest.mark.parametrize("path", [
    "/api/main/mute?mute=true",
    "/action/invalid_action_xyz",
    "/api/gostream/stream/stop",
    "/api/hymn",
])
def test_write_routes_need_login(anon_client, path):
    assert anon_client.post(path).status_code == 401


@pytest.mark.parametrize("path", ["/api/hymn/state", "/hymn/displaynum.txt", "/api/hymns"])
def test_read_routes_stay_open(anon_client, path):
    assert anon_client.get(path).status_code == 200


@pytest.mark.parametrize("path", ["/", "/hymn/control.html", "/hymn/main.html"])
def test_control_pages_redirect_to_login(anon_client, path):
    resp = anon_client.get(path)
    assert resp.status_code == 303
    assert resp.headers["location"].startswith("/login?next=")


def test_login_sets_session_cookie(anon_client):
    resp = anon_client.post("/login", data={"pin": auth._pin(), "next": "/hymn/control.html"})
    assert resp.status_code == 303
    assert resp.headers["location"] == "/hymn/control.html"
    cookie = resp.headers["set-cookie"].lower()
    assert "samesite=strict" in cookie
    assert "httponly" in cookie
    assert anon_client.post("/api/main/mute?mute=false").status_code == 200


def test_login_rejects_offsite_next(anon_client):
    resp = anon_client.post("/login", data={"pin": auth._pin(), "next": "//evil.example/"})
    assert resp.headers["location"] == "/"


def test_wrong_pin_locks_out(anon_client):
    wrong = "x" + auth._pin()
    for _ in range(auth.MAX_FAILURES):
        assert anon_client.post("/login", data={"pin": wrong}).status_code == 401
    # Even the right PIN is refused during the lockout.
    assert anon_client.post("/login", data={"pin": auth._pin()}).status_code == 429


def test_cross_origin_post_refused_even_with_session(anon_client):
    anon_client.cookies.set(auth.COOKIE_NAME, auth.session_token())
    resp = anon_client.post("/action/invalid_action_xyz", headers={"Origin": "http://evil.example"})
    assert resp.status_code == 403


def test_websocket_without_login_can_listen_but_not_command(anon_client):
    with anon_client.websocket_connect("/ws") as ws:
        for _ in range(WS_SNAPSHOT_COUNT):
            ws.receive_json()
        ws.send_json({"action": "set_main_mute", "mute": True})
        assert ws.receive_json()["type"] == "auth_required"


def test_websocket_from_other_origin_refused(anon_client):
    with pytest.raises(WebSocketDisconnect):
        with anon_client.websocket_connect("/ws", headers={"Origin": "http://evil.example"}) as ws:
            ws.receive_json()
