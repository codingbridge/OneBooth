"""Two-way WebSocket sync for mixer, hymn and PPT commands."""

import pytest

from app.services.ppt_service import ppt_service


def test_websocket_sync(client):
    with client.websocket_connect("/ws") as ws:
        # The first three messages are snapshots.
        assert ws.receive_json()["type"] == "full_state"
        assert ws.receive_json()["type"] == "hymn_state"
        assert ws.receive_json()["type"] == "gostream_state"

        # Audio fader
        ws.send_json({"action": "set_channel_fader", "channel": 4, "value": 0.65})
        update_msg = ws.receive_json()
        assert update_msg["type"] == "channel_update"
        assert update_msg["data"]["id"] == 4
        assert update_msg["data"]["fader"] == pytest.approx(0.65, abs=0.005)

        # +48V phantom
        ws.send_json({"action": "set_channel_phantom", "channel": 2, "phantom": True})
        phantom_msg = ws.receive_json()
        assert phantom_msg["type"] == "channel_update"
        assert phantom_msg["data"]["id"] == 2
        assert phantom_msg["data"]["phantom"] is True

        # Hymn set
        ws.send_json({"action": "set_hymn", "num": "905"})
        hymn_msg = ws.receive_json()
        assert hymn_msg["type"] == "hymn_update"
        assert hymn_msg["data"]["num"] == "905"

        # Hymn scroll
        ws.send_json({"action": "scroll_hymn", "direction": "top"})
        scroll_msg = ws.receive_json()
        assert scroll_msg["type"] == "hymn_scroll"
        assert scroll_msg["data"]["cmd"] == "top"

        # PPT action
        ws.send_json({"action": "ppt_action", "command": "goto_ppt"})
        ppt_msg = ws.receive_json()
        assert ppt_msg["type"] == "ppt_status"
        assert ppt_msg["data"]["command"] == "goto_ppt"


def test_snapshot_says_what_is_showing(client, monkeypatch):
    monkeypatch.setattr(ppt_service, "showing", "hymn")
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        data = ws.receive_json()["data"]
        assert data["showing"] == "hymn"
        assert isinstance(data["history"], list)
