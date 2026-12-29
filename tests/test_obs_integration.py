import importlib.util
import json
import socket
import struct
import tempfile
import time
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.request import urlopen
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1] / "addons" / "obs-integration"
spec = importlib.util.spec_from_file_location("obs_integration", ROOT / "addon.py")
obs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(obs)


class FrameTests(unittest.TestCase):
    def setUp(self):
        self.settings = obs.parse_settings({})
        self.lines = [
            SimpleNamespace(time=1, text="Hello world", chars=[(1+i*.1, 1+(i+1)*.1) for i in range(11)], end=2.1),
            SimpleNamespace(time=9, text="Next line", chars=None, end=11),
        ]
        self.times = [1, 9]

    def frame(self, pos, playing=True):
        return obs.frame_for(self.lines, self.times, pos, playing, self.settings)

    def test_timing(self):
        self.assertEqual(self.frame(.5)["text"], "")
        self.assertEqual(self.frame(1)["text"], "Hello world")
        self.assertEqual(self.frame(1.25)["words"][0]["fill"], 50)
        self.assertEqual(self.frame(2.2)["words"][-1]["fill"], 100)
        self.assertEqual(self.frame(7)["text"], "")
        self.assertEqual(self.frame(9)["text"], "Next line")
        self.assertEqual(self.frame(9)["words"], [])
        self.assertEqual(self.frame(1.25)["text"], "Hello world")  # backward seek

    def test_pause_offset_upcoming(self):
        self.assertEqual(self.frame(2, False)["text"], "")
        self.settings["hide_paused"] = False
        self.assertEqual(self.frame(2, False)["text"], "Hello world")
        self.settings["offset_ms"] = 500
        self.settings["next_line"] = True
        self.assertEqual(self.frame(.5)["next"], "Next line")

    def test_hidden_overlay_does_not_gate(self):
        overlay = SimpleNamespace(track=SimpleNamespace(duration=20), state="ok",
            user_hidden=True, in_game=True, lines=self.lines, times=self.times,
            position=lambda: 1.5, raw_position=lambda: 1.5, playing=True)
        self.assertEqual(obs.overlay_frame(overlay, self.settings)["text"], "Hello world")
        overlay.state = "missing"
        self.assertEqual(obs.overlay_frame(overlay, self.settings)["text"], "")

    def test_callback_fallback(self):
        now = [10.0]
        fallback = obs.CallbackPlayback(lambda: now[0])
        fallback.on_lyrics("a", [{"time": 1, "text": "Test", "end": 2}])
        fallback.on_track({"key": "a", "playing": True, "position": 0.5})
        self.assertEqual(fallback.snapshot(self.settings)["text"], "")
        now[0] += 1
        self.assertEqual(fallback.snapshot(self.settings)["text"], "Test")
        fallback.on_track({"key": "b", "playing": True, "position": 1})
        self.assertEqual(fallback.snapshot(self.settings)["text"], "")
        fallback.on_track(None)
        self.assertEqual(fallback.snapshot(self.settings)["text"], "")

    def test_release_metadata(self):
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["id"], "obs-integration")
        self.assertEqual(manifest["version"], "1.4.0")
        self.assertEqual(manifest["api_version"], 1)
        self.assertTrue((ROOT / manifest["entry"]).is_file())
        self.assertLessEqual(len(manifest["listing"]["tags"]), 8)
        png = (ROOT / "thumbnail.png").read_bytes()
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(struct.unpack(">II", png[16:24]), (1280, 640))

    def test_settings_validation(self):
        s = obs.parse_settings({"port":"bad", "text_color":"invalid", "font_size":"NaN",
                                "position":"bad", "offset_ms":"-999999"})
        self.assertEqual(s["port"], obs.DEFAULT_PORT)
        self.assertEqual(s["text_color"], "#FFFFFF")
        self.assertEqual(s["font_size"], 64)
        self.assertEqual(s["position"], "bottom")
        self.assertEqual(s["offset_ms"], -10000)

    def test_independent_profile_persistence(self):
        with tempfile.TemporaryDirectory() as folder:
            original, first = obs.load_display(folder, obs.parse_settings({}))
            self.assertTrue(first)
            self.assertEqual(original["fps"], 60)
            profile = obs.parse_display(dict(original, mode="classic", tilt=False,
                                             resolution="1280x720", scale=9, fps=30))
            obs.save_display(folder, profile)
            restored, first = obs.load_display(folder, obs.parse_settings({"follow_display":False}))
            self.assertFalse(first)
            self.assertEqual(restored, profile)
            self.assertEqual(restored["scale"], 1.6)
            self.assertFalse(restored["tilt"])

    def test_edit_template_profile(self):
        default = obs.parse_display({})
        self.assertEqual(default["edit_model"], "original")
        self.assertEqual(default["edit_side"], "right")
        self.assertFalse(default["block_album"])
        invalid = obs.parse_display({"edit_model": "unknown", "edit_side": "top", "block_album": "true"})
        self.assertEqual(invalid, default)
        for template in ("original", "block", "paper"):
            with tempfile.TemporaryDirectory() as folder:
                profile = obs.parse_display({"edit_model": template, "edit_side": "left", "block_album": True})
                obs.save_display(folder, profile)
                restored, first = obs.load_display(folder, obs.parse_settings({}))
                self.assertEqual(restored, profile)
                self.assertFalse(first)
                self.assertEqual(obs.effective_edit_model(restored, None), "original")
                new_host = SimpleNamespace(edit_model=lambda: None, draw_model=lambda: None)
                self.assertEqual(obs.effective_edit_model(restored, new_host), template)

    def test_independent_template_sizes_migrate_and_copy(self):
        old = obs.parse_display({"scale": 1.4})
        self.assertEqual((old["scale"], old["block_scale"], old["paper_scale"]), (1.4, 1.4, 1.4))
        profile = obs.parse_display(dict(old, block_scale=.1, paper_scale=.55))
        self.assertEqual((profile["scale"], profile["block_scale"], profile["paper_scale"]), (1.4, .3, .55))
        older = obs.desktop_appearance({"scale": .85, "mode": "edit"})
        self.assertEqual((older["block_scale"], older["paper_scale"]), (.85, .85))
        latest = obs.desktop_appearance({"scale": .85, "block_scale": .45, "paper_scale": .6})
        self.assertEqual((latest["scale"], latest["block_scale"], latest["paper_scale"]), (.85, .45, .6))

    def test_legacy_migration(self):
        with tempfile.TemporaryDirectory() as folder:
            profile, first = obs.load_display(folder, obs.parse_settings({"follow_display":False,"offset_ms":150}))
            self.assertTrue(first)
            self.assertEqual(profile["mode"], "legacy")
            self.assertEqual(profile["offset_ms"], 150)


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.now = [100.0]
        self.server = obs.LoopbackSource(0, "test-secret", {
            "": ("text/html", b"<html>test</html>")
        })
        self.server.publish(dict(obs.blank(obs.parse_settings({})), text="local sample"))

    def tearDown(self):
        self.server.stop()

    def test_pages_and_state(self):
        with urlopen(self.server.url, timeout=2) as res:
            self.assertEqual(res.status, 200)
            self.assertEqual(res.read(), b"<html>test</html>")
            self.assertEqual(res.headers["Cache-Control"], "no-store")
            self.assertIsNone(res.headers.get("Access-Control-Allow-Origin"))
        with urlopen(self.server.url+"state", timeout=2) as res:
            self.assertEqual(json.load(res)["text"], "local sample")
        for path in ["http://127.0.0.1:%s/state" % self.server.port,
                     self.server.url+"../state", self.server.url+"addon.py"]:
            with self.assertRaises(HTTPError) as err:
                urlopen(path, timeout=2)
            self.assertEqual(err.exception.code, 404)

    def test_latest_frame_and_concurrent_long_poll(self):
        self.server.set_native(True)
        with urlopen(self.server.url+"frame-v2", timeout=2) as res:
            self.assertIsNone(res.headers.get("X-FTL-Sequence"))
            seq = json.load(res)["sequence"]
        responses = []
        def wait_frame():
            with urlopen(self.server.url+"frame-v2?after="+seq, timeout=2) as res:
                responses.append((res.status, res.read(), res.headers.get("Content-Type")))
        threads = [threading.Thread(target=wait_frame) for _ in range(2)]
        for t in threads:
            t.start()
        time.sleep(.04)
        self.server.publish_native(b"test-png", (1920,1080,25,40), self.server.clock())
        for t in threads:
            t.join(2)
        self.assertEqual(len(responses), 2)
        for status, body, kind in responses:
            self.assertEqual(status, 200)
            self.assertEqual(kind, "application/octet-stream")
            magic, seq2, width, height, x, y = struct.unpack(">4sIIIII", body[:24])
            self.assertEqual((magic, width, height, x, y, body[24:]),
                             (b"FTL2",1920,1080,25,40,b"test-png"))
            self.assertNotEqual(seq, str(seq2))
        seq2 = str(seq2)
        with urlopen(self.server.url+"frame-v2?after="+seq2, timeout=2) as res:
            self.assertEqual(res.status, 204)
        self.server.clear_native()
        with urlopen(self.server.url+"frame-v2?after="+seq2, timeout=2) as res:
            self.assertEqual(json.load(res)["text"], "")

    def test_bad_host(self):
        with socket.create_connection((obs.HOST, self.server.port), timeout=1) as conn:
            conn.sendall(b"GET /test-secret/state HTTP/1.1\r\nHost: foreign.example\r\n\r\n")
            self.assertIn(b"400 Bad Request", conn.recv(4096))

    def test_stale_snapshot_and_rebind(self):
        self.server.snapshot = (time.monotonic() - 3, self.server.snapshot[1])
        with urlopen(self.server.url+"state", timeout=2) as res:
            self.assertEqual(json.load(res)["text"], "")
        port = self.server.port
        self.server.stop()
        replacement = obs.LoopbackSource(port, "test-secret", {})
        replacement.stop()

    def test_token_persistent(self):
        with tempfile.TemporaryDirectory() as folder:
            a = obs.get_token(folder)
            self.assertEqual(len(a), 48)
            self.assertEqual(a, obs.get_token(folder))


if __name__ == "__main__":
    unittest.main()
