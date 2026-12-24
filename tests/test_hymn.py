"""Hymn selection, scrolling, history and the legacy display endpoints."""

from conftest import WS_SNAPSHOT_COUNT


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
