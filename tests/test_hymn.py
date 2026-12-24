"""Hymn selection, scrolling, history and the legacy display endpoints."""

from conftest import WS_SNAPSHOT_COUNT

from app.routes import ws as ws_routes
from app.services.hymn_service import hymn_service


def test_hymn_endpoints(client):
    resp = client.post("/api/hymn", data={"num": "902"})
    assert resp.status_code == 200
    assert resp.text == "OK"

    # displaynum.txt compatibility
    resp_txt = client.get("/hymn/displaynum.txt")
    assert resp_txt.status_code == 200
    assert resp_txt.text == "902"

    resp_state = client.get("/api/hymn/state")
    assert resp_state.status_code == 200
    data = resp_state.json()
    assert data["num"] == "902"

    assert client.post("/api/scroll", data={"direction": "up"}).status_code == 200

    # Polymorphic /api/state with ?since= returns hymn state
    resp_poly = client.get(f"/api/state?since={data['seq']}")
    assert resp_poly.status_code == 200
    poly_data = resp_poly.json()
    assert poly_data["num"] == "902"
    assert any(ev["cmd"] == "up" for ev in poly_data["events"])

    resp_hist = client.get("/api/history")
    assert resp_hist.status_code == 200
    assert any(item["num"] == "902" for item in resp_hist.json())


def test_unknown_hymn_is_not_projected(client):
    client.post("/api/hymn", data={"num": "902"})
    assert client.post("/api/hymn", data={"num": "123"}).status_code == 400
    assert client.get("/hymn/displaynum.txt").text == "902"

    # Leading zeros are stripped by display.html, so "012B" finds hymn12B.html.
    assert client.post("/api/hymn", data={"num": "012B"}).status_code == 200

    with client.websocket_connect("/ws") as ws:
        for _ in range(WS_SNAPSHOT_COUNT):
            ws.receive_json()
        ws.send_json({"action": "set_hymn", "num": "123"})
        err = ws.receive_json()
        assert err["type"] == "hymn_error"
        assert err["data"]["num"] == "123"


def _snapshot(ws):
    """Read the snapshot messages and return the hymn one."""
    return [ws.receive_json() for _ in range(WS_SNAPSHOT_COUNT)][1]["data"]


def test_projector_reports_what_it_shows(client, monkeypatch):
    monkeypatch.setattr(ws_routes, "_is_booth_pc", lambda websocket: True)
    with client.websocket_connect("/ws") as console:
        assert _snapshot(console)["position"] is None
        with client.websocket_connect("/ws") as projector:
            _snapshot(projector)
            report = {"action": "projector_position", "num": "902", "top": 1.5, "bottom": 7}
            projector.send_json({**report, "top": float("nan")})  # ignored
            projector.send_json(report)
            msg = console.receive_json()
            assert msg == {"type": "hymn_position", "data": {"num": "902", "top": 1.5, "bottom": 7.0}}
        # Closing the projector page clears it.
        assert console.receive_json() == {"type": "hymn_position", "data": None}


def test_only_the_booth_pc_reports_a_position(client):
    # The test client's address is not the booth PC's.
    with client.websocket_connect("/ws") as ws:
        _snapshot(ws)
        ws.send_json({"action": "projector_position", "num": "902", "top": 0, "bottom": 3})
        ws.send_json({"action": "ping"})
        assert ws.receive_json()["type"] == "pong"
    assert hymn_service.get_position() is None


def test_scroll_to_line(client):
    client.post("/api/hymn", data={"num": "902"})
    since = client.get("/api/hymn/state").json()["seq"]
    with client.websocket_connect("/ws") as ws:
        _snapshot(ws)
        ws.send_json({"action": "scroll_hymn_to", "num": "902", "line": 4})
        msg = ws.receive_json()
        assert msg["type"] == "hymn_scroll"
        assert (msg["data"]["cmd"], msg["data"]["line"], msg["data"]["frac"]) == ("line", 4, 0)

        # A tap on a hymn that is no longer the current one must not move the projector.
        ws.send_json({"action": "scroll_hymn_to", "num": "905", "line": 1})
        assert ws.receive_json()["type"] == "hymn_scroll_error"

    events = client.get(f"/api/hymn/state?since={since}").json()["events"]
    assert [(ev["cmd"], ev["line"]) for ev in events] == [("line", 4)]


def test_scroll_to_line_needs_login(anon_client):
    with anon_client.websocket_connect("/ws") as ws:
        _snapshot(ws)
        ws.send_json({"action": "scroll_hymn_to", "num": "902", "line": 4})
        assert ws.receive_json()["type"] == "auth_required"


def test_browser_checks_for_newer_projector_page(anon_client):
    resp = anon_client.get("/hymn/display.html")
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-cache"
    again = anon_client.get("/hymn/display.html", headers={"If-None-Match": resp.headers["etag"]})
    assert again.status_code == 304
    assert again.headers["cache-control"] == "no-cache"
