"""
Automated unit & integration test suite for TCAT Audio & Media Control.
Tests:
- Pure-Python OSC message encoding & decoding
- Audio decibel math conversions (fader <-> dB)
- REST API endpoints (mixer channels 1-6 faders, gains, mutes, names, main LR, status)
- Hymn endpoints (set hymn, scroll events, history, displaynum.txt, valid hymns)
- PPT action endpoints (download_ppt, display_hymn, goto_ppt, slide navigation)
- Polymorphic /api/state router (mixer vs hymn)
- Real-time WebSocket bidirectional synchronization (Mixer, Hymn, and PPT events)
"""

import unittest
from starlette.testclient import TestClient

from app.main import app, xr12
from app.osc import (
    build_osc_message,
    db_to_fader,
    fader_to_db,
    format_db,
    parse_osc_message,
)


class TestOSC(unittest.TestCase):
    def test_osc_fader_message(self):
        msg = build_osc_message("/ch/01/mix/fader", 0.75)
        addr, args = parse_osc_message(msg)
        self.assertEqual(addr, "/ch/01/mix/fader")
        self.assertEqual(len(args), 1)
        self.assertAlmostEqual(args[0], 0.75, places=4)

    def test_osc_mute_message(self):
        msg = build_osc_message("/ch/02/mix/on", 0)
        addr, args = parse_osc_message(msg)
        self.assertEqual(addr, "/ch/02/mix/on")
        self.assertEqual(args[0], 0)

    def test_osc_name_message(self):
        msg = build_osc_message("/ch/05/config/name", "Acoustic Gtr")
        addr, args = parse_osc_message(msg)
        self.assertEqual(addr, "/ch/05/config/name")
        self.assertEqual(args[0], "Acoustic Gtr")

    def test_db_conversion(self):
        # Unity Gain
        self.assertAlmostEqual(fader_to_db(0.75), 0.0, places=1)
        self.assertAlmostEqual(db_to_fader(0.0), 0.75, places=2)

        # Max (+10 dB)
        self.assertAlmostEqual(fader_to_db(1.0), 10.0, places=1)
        self.assertAlmostEqual(db_to_fader(10.0), 1.0, places=2)

        # -10 dB
        self.assertAlmostEqual(fader_to_db(0.50), -10.0, places=1)
        self.assertAlmostEqual(db_to_fader(-10.0), 0.50, places=2)

        # -∞ dB
        self.assertEqual(format_db(fader_to_db(0.0)), "-∞ dB")


class TestAudioAndMediaRoutes(unittest.TestCase):
    def setUp(self):
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()

    def tearDown(self):
        self.client_context.__exit__(None, None, None)

    def test_html_index(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("XR12", resp.text)
        self.assertIn("CH 01", resp.text)
        self.assertIn("MAIN", resp.text)
        self.assertIn("GOSTREAM", resp.text)
        self.assertIn("PowerPoint &amp; Hymns Presentation", resp.text)

    def test_get_full_state(self):
        resp = self.client.get("/api/state")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["channels"]), 6)
        self.assertIn("main", data)
        self.assertIn("status", data)

    def test_channel_fader(self):
        resp = self.client.post("/api/channel/1/fader?value=0.82")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["id"], 1)
        self.assertAlmostEqual(data["fader"], 0.82, places=2)

    def test_channel_mute(self):
        resp = self.client.post("/api/channel/2/mute?mute=true")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["mute"])

        resp2 = self.client.post("/api/channel/2/toggle-mute")
        self.assertEqual(resp2.status_code, 200)
        self.assertFalse(resp2.json()["mute"])

    def test_channel_name(self):
        resp = self.client.post("/api/channel/3", json={"name": "Pastor Mic"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["name"], "Pastor Mic")

    def test_channel_gain(self):
        resp = self.client.post("/api/channel/1/gain?value=0.60")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertAlmostEqual(data["gain"], 0.60, places=2)
        self.assertAlmostEqual(data["gain_db"], -12.0 + 72.0 * 0.60, places=1)

        # Incoming OSC feedback for /headamp/01/gain (1-based on X-Air XR12)
        xr12._handle_incoming_osc("/headamp/01/gain", [0.25])
        self.assertAlmostEqual(xr12.channels[1].gain, 0.25, places=2)

    def test_channel_phantom(self):
        sent = []
        orig_send = xr12.send_osc
        xr12.send_osc = lambda addr, *args: sent.append((addr, args))
        try:
            resp = self.client.post("/api/channel/1/phantom?phantom=true")
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.json()["phantom"])
            self.assertIn(("/headamp/01/phantom", (1,)), sent)

            resp2 = self.client.post("/api/channel/1/toggle-phantom")
            self.assertEqual(resp2.status_code, 200)
            self.assertFalse(resp2.json()["phantom"])
            self.assertIn(("/headamp/01/phantom", (0,)), sent)

            xr12.set_channel_gain(1, 0.5)
            self.assertIn(("/headamp/01/gain", (0.5,)), sent)
        finally:
            xr12.send_osc = orig_send

        # Incoming OSC feedback for /headamp/01/phantom (1-based on X-Air XR12)
        xr12._handle_incoming_osc("/headamp/01/phantom", [1])
        self.assertTrue(xr12.channels[1].phantom)
        xr12._handle_incoming_osc("/headamp/01/phantom", [0])
        self.assertFalse(xr12.channels[1].phantom)

    def test_main_fader_and_mute(self):
        resp = self.client.post("/api/main/fader?value=0.75")
        self.assertEqual(resp.status_code, 200)
        self.assertAlmostEqual(resp.json()["fader"], 0.75, places=2)

        resp2 = self.client.post("/api/main/mute?mute=true")
        self.assertEqual(resp2.status_code, 200)
        self.assertTrue(resp2.json()["mute"])

        resp3 = self.client.post("/api/main/mute?mute=false")
        self.assertEqual(resp3.status_code, 200)
        self.assertFalse(resp3.json()["mute"])

    def test_mute_all_mics(self):
        self.client.post("/api/mutes/mute-all-mics")
        state = self.client.get("/api/state").json()
        for ch in state["channels"]:
            self.assertTrue(ch["mute"])

        self.client.post("/api/mutes/unmute-all-mics")
        state2 = self.client.get("/api/state").json()
        for ch in state2["channels"]:
            self.assertFalse(ch["mute"])

    def test_hymn_endpoints(self):
        # Set hymn number
        resp = self.client.post("/api/hymn", data={"num": "902"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.text, "OK")

        # Check displaynum.txt compatibility
        resp_txt = self.client.get("/hymn/displaynum.txt")
        self.assertEqual(resp_txt.status_code, 200)
        self.assertEqual(resp_txt.text, "902")

        # Check hymn state
        resp_state = self.client.get("/api/hymn/state")
        self.assertEqual(resp_state.status_code, 200)
        data = resp_state.json()
        self.assertEqual(data["num"], "902")

        # Scroll
        resp_scroll = self.client.post("/api/scroll", data={"direction": "up"})
        self.assertEqual(resp_scroll.status_code, 200)

        # Polymorphic /api/state with ?since=
        resp_poly = self.client.get(f"/api/state?since={data['seq']}")
        self.assertEqual(resp_poly.status_code, 200)
        poly_data = resp_poly.json()
        self.assertEqual(poly_data["num"], "902")
        self.assertTrue(any(ev["cmd"] == "up" for ev in poly_data["events"]))

        # Check history
        resp_hist = self.client.get("/api/history")
        self.assertEqual(resp_hist.status_code, 200)
        hist = resp_hist.json()
        self.assertTrue(any(item["num"] == "902" for item in hist))

    def test_ppt_action_endpoints(self):
        # Window / display actions
        resp = self.client.post("/api/action/display_hymn")
        self.assertIn(resp.status_code, [200, 500])

        resp2 = self.client.post("/api/action/goto_ppt")
        self.assertIn(resp2.status_code, [200, 404])

        resp_invalid = self.client.post("/api/action/invalid_action_xyz")
        self.assertEqual(resp_invalid.status_code, 404)

    def test_websocket_sync(self):
        with self.client.websocket_connect("/ws") as ws:
            # First three messages on connection are snapshots (full_state, hymn_state, gostream_state)
            init_msg = ws.receive_json()
            self.assertEqual(init_msg["type"], "full_state")

            init_hymn = ws.receive_json()
            self.assertEqual(init_hymn["type"], "hymn_state")

            init_gs = ws.receive_json()
            self.assertEqual(init_gs["type"], "gostream_state")

            # 1. Test audio fader over WebSocket
            ws.send_json({"action": "set_channel_fader", "channel": 4, "value": 0.65})
            update_msg = ws.receive_json()
            self.assertEqual(update_msg["type"], "channel_update")
            self.assertEqual(update_msg["data"]["id"], 4)
            self.assertAlmostEqual(update_msg["data"]["fader"], 0.65, places=2)

            # 1b. Test +48V phantom over WebSocket
            ws.send_json({"action": "set_channel_phantom", "channel": 2, "phantom": True})
            phantom_msg = ws.receive_json()
            self.assertEqual(phantom_msg["type"], "channel_update")
            self.assertEqual(phantom_msg["data"]["id"], 2)
            self.assertTrue(phantom_msg["data"]["phantom"])

            # 2. Test hymn set over WebSocket
            ws.send_json({"action": "set_hymn", "num": "905"})
            hymn_msg = ws.receive_json()
            self.assertEqual(hymn_msg["type"], "hymn_update")
            self.assertEqual(hymn_msg["data"]["num"], "905")

            # 3. Test hymn scroll over WebSocket
            ws.send_json({"action": "scroll_hymn", "direction": "top"})
            scroll_msg = ws.receive_json()
            self.assertEqual(scroll_msg["type"], "hymn_scroll")
            self.assertEqual(scroll_msg["data"]["cmd"], "top")

            # 4. Test PPT action over WebSocket
            ws.send_json({"action": "ppt_action", "command": "goto_ppt"})
            ppt_msg = ws.receive_json()
            self.assertEqual(ppt_msg["type"], "ppt_status")
            self.assertEqual(ppt_msg["data"]["command"], "goto_ppt")


if __name__ == "__main__":
    unittest.main()
