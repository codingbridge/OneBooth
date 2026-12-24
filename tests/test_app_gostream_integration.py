"""Integration tests for Osee GoStream Deck routes inside AudioControl main app."""

import pytest
from fastapi.testclient import TestClient
from app import auth
from app.main import app
from app.state import gostream

AUTH_COOKIES = {auth.COOKIE_NAME: auth.session_token()}

@pytest.fixture(autouse=True)
def setup_mock_gostream():
    # Ensure gostream client is in mock mode for unit tests
    gostream.mock_mode = True
    gostream.state.connected = True
    gostream.state.mock_mode = True

def test_app_gostream_status():
    with TestClient(app, cookies=AUTH_COOKIES) as client:
        res = client.get("/api/gostream/status")
        assert res.status_code == 200
        data = res.json()
        assert "pgm" in data
        assert "pvw" in data
        assert "streaming" in data
        assert "pip_enabled" in data

def test_app_gostream_pgm_pvw_cut_auto():
    with TestClient(app, cookies=AUTH_COOKIES) as client:
        # PGM switch
        res = client.post("/api/gostream/pgm/3")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"
        assert res.json()["pgm"] == 3

        # PVW switch
        res = client.post("/api/gostream/pvw/4")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"
        assert res.json()["pvw"] == 4

        # CUT transition
        res = client.post("/api/gostream/cut")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"
        assert res.json()["pgm"] == 4
        assert res.json()["pvw"] == 3

        # AUTO transition
        res = client.post("/api/gostream/auto")
        assert res.status_code == 200
        assert res.json()["status"] == "ok"
        assert res.json()["pgm"] == 3
        assert res.json()["pvw"] == 4

def test_app_gostream_streaming():
    with TestClient(app, cookies=AUTH_COOKIES) as client:
        # Start stream
        res = client.post("/api/gostream/stream/start")
        assert res.status_code == 200
        assert res.json()["streaming"] is True

        # Stop stream
        res = client.post("/api/gostream/stream/stop")
        assert res.status_code == 200
        assert res.json()["streaming"] is False

def test_app_gostream_pip():
    with TestClient(app, cookies=AUTH_COOKIES) as client:
        # Toggle PiP
        res = client.post("/api/gostream/pip/toggle")
        assert res.status_code == 200

        # Set PiP source
        res = client.post("/api/gostream/pip/source/2")
        assert res.status_code == 200
        assert res.json()["pip_source"] == 2

        # Set PiP position
        res = client.post("/api/gostream/pip/position/top_left")
        assert res.status_code == 200
        assert res.json()["pip_position"] == "top_left"

        # Set PiP size
        res = client.post("/api/gostream/pip/size/large")
        assert res.status_code == 200
        assert res.json()["pip_size"] == "large"


def test_app_gostream_pip_auto_tracks_opposite_cam():
    with TestClient(app, cookies=AUTH_COOKIES) as client:
        # CAM 1 on PGM -> PiP source becomes CAM 2
        res = client.post("/api/gostream/pgm/1")
        assert res.status_code == 200
        assert client.get("/api/gostream/status").json()["pip_source"] == 2

        # Cue CAM 2 on PVW and CUT -> CAM 2 on PGM, PiP source becomes CAM 1
        client.post("/api/gostream/pvw/2")
        res = client.post("/api/gostream/cut")
        assert res.status_code == 200
        assert res.json()["pgm"] == 2
        assert client.get("/api/gostream/status").json()["pip_source"] == 1

        # CUT back -> CAM 1 on PGM, PiP source becomes CAM 2
        res = client.post("/api/gostream/cut")
        assert res.status_code == 200
        assert res.json()["pgm"] == 1
        assert client.get("/api/gostream/status").json()["pip_source"] == 2


def _send(client, payload):
    """Send one WebSocket command and wait until the server has handled it."""
    with client.websocket_connect("/ws") as ws:
        ws.send_json(payload)
        ws.send_json({"action": "ping"})
        messages = []
        while not messages or messages[-1]["type"] != "pong":
            messages.append(ws.receive_json())
    return messages


@pytest.mark.parametrize("start_pgm", [1, 2, 3])
@pytest.mark.parametrize("start_pip", [True, False])
@pytest.mark.parametrize("camera", [1, 2])
@pytest.mark.parametrize("pip", [True, False])
def test_set_scene_from_any_state(start_pgm, start_pip, camera, pip):
    with TestClient(app, cookies=AUTH_COOKIES) as client:
        gostream.state.pgm = start_pgm
        gostream.state.pvw = 4
        gostream.state.pip_enabled = start_pip
        # The second tap must leave the picture as it is.
        for _ in range(2):
            _send(client, {"action": "gostream_set_scene", "camera": camera, "pip": pip})
            assert gostream.state.pgm == camera
            assert gostream.state.pip_enabled is pip
            assert gostream.state.pip_source == 3 - camera


def test_offline_commands_are_reported(monkeypatch):
    with TestClient(app, cookies=AUTH_COOKIES) as client:
        async def not_sent(cmd):
            return False
        monkeypatch.setattr(gostream, "send_command", not_sent)
        for payload in (
            {"action": "gostream_set_scene", "camera": 1, "pip": False},
            {"action": "gostream_start_stream"},
            {"action": "gostream_stop_stream"},
        ):
            assert any(m.get("event") == "error" for m in _send(client, payload))
