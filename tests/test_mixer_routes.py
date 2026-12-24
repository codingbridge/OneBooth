"""Console page and XR12 mixer REST routes."""

import pytest

from app.state import xr12


def test_html_index(client):
    resp = client.get("/")
    assert resp.status_code == 200
    for text in ("XR12", "Interpreter", "Main volume", "Speaker + small slides", "PowerPoint &amp; Hymns Presentation"):
        assert text in resp.text


def test_get_full_state(client):
    resp = client.get("/api/state")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["channels"]) == 6
    assert "main" in data
    assert "status" in data


def test_channel_fader(client):
    resp = client.post("/api/channel/1/fader?value=0.82")
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == 1
    assert data["fader"] == pytest.approx(0.82, abs=0.005)


def test_channel_mute(client):
    resp = client.post("/api/channel/2/mute?mute=true")
    assert resp.status_code == 200
    assert resp.json()["mute"] is True

    resp2 = client.post("/api/channel/2/toggle-mute")
    assert resp2.status_code == 200
    assert resp2.json()["mute"] is False


def test_channel_update(client):
    resp = client.post("/api/channel/3", json={"fader": 0.5, "mute": True})
    assert resp.status_code == 200
    data = resp.json()
    assert data["fader"] == pytest.approx(0.5, abs=0.005)
    assert data["mute"] is True


def test_channel_gain(client):
    resp = client.post("/api/channel/1/gain?value=0.60")
    assert resp.status_code == 200
    data = resp.json()
    assert data["gain"] == pytest.approx(0.60, abs=0.005)
    assert data["gain_db"] == pytest.approx(-12.0 + 72.0 * 0.60, abs=0.05)

    # Incoming OSC feedback for /headamp/01/gain (1-based on X-Air XR12)
    xr12._handle_incoming_osc("/headamp/01/gain", [0.25])
    assert xr12.channels[1].gain == pytest.approx(0.25, abs=0.005)


def test_channel_phantom(client, monkeypatch):
    sent = []
    monkeypatch.setattr(xr12, "send_osc", lambda addr, *args: sent.append((addr, args)))

    resp = client.post("/api/channel/1/phantom?phantom=true")
    assert resp.status_code == 200
    assert resp.json()["phantom"] is True
    assert ("/headamp/01/phantom", (1,)) in sent

    resp2 = client.post("/api/channel/1/toggle-phantom")
    assert resp2.status_code == 200
    assert resp2.json()["phantom"] is False
    assert ("/headamp/01/phantom", (0,)) in sent

    xr12.set_channel_gain(1, 0.5)
    assert ("/headamp/01/gain", (0.5,)) in sent

    # Incoming OSC feedback for /headamp/01/phantom (1-based on X-Air XR12)
    xr12._handle_incoming_osc("/headamp/01/phantom", [1])
    assert xr12.channels[1].phantom is True
    xr12._handle_incoming_osc("/headamp/01/phantom", [0])
    assert xr12.channels[1].phantom is False


def test_main_fader_and_mute(client):
    resp = client.post("/api/main/fader?value=0.75")
    assert resp.status_code == 200
    assert resp.json()["fader"] == pytest.approx(0.75, abs=0.005)

    resp2 = client.post("/api/main/mute?mute=true")
    assert resp2.status_code == 200
    assert resp2.json()["mute"] is True

    resp3 = client.post("/api/main/mute?mute=false")
    assert resp3.status_code == 200
    assert resp3.json()["mute"] is False


def test_mute_all_mics(client):
    client.post("/api/mutes/mute-all-mics")
    assert all(ch["mute"] for ch in client.get("/api/state").json()["channels"])

    client.post("/api/mutes/unmute-all-mics")
    assert not any(ch["mute"] for ch in client.get("/api/state").json()["channels"])
