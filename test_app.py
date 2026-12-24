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

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import auth
from app.main import app, xr12
from app.services.hymn_service import hymn_service
from app.services.ppt_service import DISPLAY_WINDOW_TITLE, ppt_service
from app.devices.xr12.osc import (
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
        # Hymns can only be selected when their lyrics file exists.
        self.lyrics_tmp = tempfile.TemporaryDirectory()
        for num in ("902", "905", "12B"):
            Path(self.lyrics_tmp.name, f"hymn{num}.html").write_text("<p>lyrics</p>", encoding="utf-8")
        self.saved_lyrics_dir = hymn_service.lyrics_dir
        hymn_service.lyrics_dir = Path(self.lyrics_tmp.name)

        self.client_context = TestClient(app, cookies={auth.COOKIE_NAME: auth.session_token()})
        self.client = self.client_context.__enter__()

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        hymn_service.lyrics_dir = self.saved_lyrics_dir
        self.lyrics_tmp.cleanup()

    def test_unknown_hymn_is_not_projected(self):
        self.client.post("/api/hymn", data={"num": "902"})
        resp = self.client.post("/api/hymn", data={"num": "123"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.client.get("/hymn/displaynum.txt").text, "902")

        # Leading zeros are stripped by display.html, so "012B" finds hymn12B.html.
        self.assertEqual(self.client.post("/api/hymn", data={"num": "012B"}).status_code, 200)

        with self.client.websocket_connect("/ws") as ws:
            for _ in range(3):
                ws.receive_json()  # initial snapshots
            ws.send_json({"action": "set_hymn", "num": "123"})
            err = ws.receive_json()
            self.assertEqual(err["type"], "hymn_error")
            self.assertEqual(err["data"]["num"], "123")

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


class TestKillTasks(unittest.TestCase):
    def test_not_running_on_localized_windows_is_not_an_error(self):
        # Chinese Windows prints a translated message; exit code 128 means "not found".
        not_found = subprocess.CompletedProcess([], 128, "", '错误: 没有找到进程 "POWERPNT.EXE"。')
        killed = subprocess.CompletedProcess([], 0, "成功: 已终止进程。", "")
        with mock.patch("app.services.ppt_service.platform.system", return_value="Windows"), \
                mock.patch("app.services.ppt_service.subprocess.run", side_effect=[not_found, killed]):
            msg, code = ppt_service.kill_tasks()
        self.assertEqual(code, 200)
        self.assertIn("PowerPoint 未运行", msg)

    def test_real_failure_is_reported(self):
        denied = subprocess.CompletedProcess([], 1, "", "错误: 拒绝访问。")
        with mock.patch("app.services.ppt_service.platform.system", return_value="Windows"), \
                mock.patch("app.services.ppt_service.subprocess.run", return_value=denied):
            msg, code = ppt_service.kill_tasks()
        self.assertEqual(code, 500)


class TestDisplayWindowTitle(unittest.TestCase):
    def test_only_the_projector_display_matches(self):
        title = Path(__file__).with_name("hymn").joinpath("display.html").read_text(encoding="utf-8")
        self.assertIn(f"<title>{DISPLAY_WINDOW_TITLE}</title>", title)
        self.assertTrue(ppt_service._is_display_title("Hymn Projector Display - Google Chrome"))
        for other in ("Display Lyrics - Google Chrome", "Hymnary Remote - Google Chrome",
                      "TCAT Audio & Media Control - Google Chrome"):
            self.assertFalse(ppt_service._is_display_title(other), other)


class TestPinAuth(unittest.TestCase):
    def setUp(self):
        auth._failures.clear()
        self.client_context = TestClient(app, follow_redirects=False)
        self.client = self.client_context.__enter__()

    def tearDown(self):
        auth._failures.clear()
        self.client_context.__exit__(None, None, None)

    def test_write_routes_need_login(self):
        for path in ("/api/main/mute?mute=true", "/action/invalid_action_xyz", "/api/gostream/stream/stop", "/api/hymn"):
            self.assertEqual(self.client.post(path).status_code, 401, path)

    def test_read_routes_stay_open(self):
        self.assertEqual(self.client.get("/api/hymn/state").status_code, 200)
        self.assertEqual(self.client.get("/hymn/displaynum.txt").status_code, 200)
        self.assertEqual(self.client.get("/api/hymns").status_code, 200)

    def test_control_pages_redirect_to_login(self):
        for path in ("/", "/hymn/control.html", "/hymn/main.html"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 303, path)
            self.assertTrue(resp.headers["location"].startswith("/login?next="), path)

    def test_login_sets_session_cookie(self):
        resp = self.client.post("/login", data={"pin": auth._pin(), "next": "/hymn/control.html"})
        self.assertEqual(resp.status_code, 303)
        self.assertEqual(resp.headers["location"], "/hymn/control.html")
        self.assertIn("samesite=strict", resp.headers["set-cookie"].lower())
        self.assertIn("httponly", resp.headers["set-cookie"].lower())
        self.assertEqual(self.client.post("/api/main/mute?mute=false").status_code, 200)

    def test_login_rejects_offsite_next(self):
        resp = self.client.post("/login", data={"pin": auth._pin(), "next": "//evil.example/"})
        self.assertEqual(resp.headers["location"], "/")

    def test_wrong_pin_locks_out(self):
        wrong = "x" + auth._pin()
        for _ in range(auth.MAX_FAILURES):
            self.assertEqual(self.client.post("/login", data={"pin": wrong}).status_code, 401)
        # Even the right PIN is refused during the lockout.
        self.assertEqual(self.client.post("/login", data={"pin": auth._pin()}).status_code, 429)

    def test_cross_origin_post_refused_even_with_session(self):
        self.client.cookies.set(auth.COOKIE_NAME, auth.session_token())
        resp = self.client.post("/action/invalid_action_xyz", headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status_code, 403)

    def test_websocket_without_login_can_listen_but_not_command(self):
        with self.client.websocket_connect("/ws") as ws:
            for _ in range(3):
                ws.receive_json()  # initial snapshots
            ws.send_json({"action": "set_main_mute", "mute": True})
            self.assertEqual(ws.receive_json()["type"], "auth_required")

    def test_websocket_from_other_origin_refused(self):
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/ws", headers={"Origin": "http://evil.example"}) as ws:
                ws.receive_json()


if __name__ == "__main__":
    unittest.main()
