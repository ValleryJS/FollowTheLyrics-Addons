"""Integration smoke test for the actual browser source in Chromium.
Run with: pip install playwright && playwright install chromium.
"""
import importlib.util
import struct
import zlib
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "addons" / "obs-integration"
spec = importlib.util.spec_from_file_location("obs_browser_addon", ROOT / "addon.py")
obs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(obs)

try:
    from playwright.sync_api import sync_playwright, expect
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Playwright is not installed")
class BrowserTest(unittest.TestCase):
    def test_browser_render_and_disconnect(self):
        assets = {
            "": ("text/html; charset=utf-8", (ROOT / "overlay.html").read_bytes()),
            "overlay.css": ("text/css; charset=utf-8", (ROOT / "overlay.css").read_bytes()),
            "overlay.js": ("application/javascript; charset=utf-8", (ROOT / "overlay.js").read_bytes()),
        }
        settings = obs.parse_settings({"next_line": True})
        server = obs.LoopbackSource(0, "test-secret", assets)
        frame = [dict(obs.blank(settings), text="Sample words", next="Next sample", words=[
            {"text":"Sample", "fill":100}, {"text":" ", "fill":0}, {"text":"words", "fill":50}
        ])]
        done = threading.Event()

        def pump():
            while not done.is_set():
                server.publish(frame[0])
                done.wait(.05)

        thread = threading.Thread(target=pump, daemon=True)
        thread.start()
        self.addCleanup(server.stop)
        self.addCleanup(thread.join, 2)
        self.addCleanup(done.set)
        with sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Chromium is not installed")
            browser = pw.chromium.launch(headless=True)
            errors = []
            try:
                page = browser.new_page(viewport={"width":1280,"height":720})
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(server.url)
                page.wait_for_selector("#lyrics:not([hidden])")
                self.assertEqual(page.locator("#current").inner_text(), "Sample words")
                self.assertEqual(page.locator(".word.sung").count(), 1)
                self.assertEqual(page.locator(".word.partial").count(), 1)
                self.assertEqual(page.locator("#upcoming").inner_text(), "Next sample")
                self.assertEqual(page.evaluate("getComputedStyle(document.body).backgroundColor"), "rgba(0, 0, 0, 0)")
                # An identical URL can be used in a second scene.
                second = browser.new_page()
                second.goto(server.url)
                second.wait_for_selector("#lyrics:not([hidden])")
                self.assertEqual(second.locator("#current").inner_text(), "Sample words")
                second.close()
                # Lyrics are data, never HTML.
                frame[0] = dict(obs.blank(settings), text="<script>alert(1)</script>")
                expect(page.locator("#current")).to_have_text("<script>alert(1)</script>")
                self.assertEqual(page.locator("#current script").count(), 0)
                # Native mode receives an alpha PNG, not a second HTML lyric.
                def chunk(kind, value):
                    return (struct.pack(">I", len(value)) + kind + value
                            + struct.pack(">I", zlib.crc32(kind + value)))
                png = (b"\x89PNG\r\n\x1a\n"
                       + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 8, 6, 0, 0, 0))
                       + chunk(b"IDAT", zlib.compress(b"\0\xff\0\0\xff\0\0\0\0"))
                       + chunk(b"IEND", b""))
                server.set_native(True)
                server.publish_native(png, (4,3,1,1), time.monotonic())
                page.wait_for_selector("#native:not([hidden])")
                self.assertTrue(page.locator("#lyrics").is_hidden())
                self.assertEqual(page.evaluate("Array.from(document.querySelector('#native').getContext('2d').getImageData(1,1,2,1).data)"),
                                 [255, 0, 0, 255, 0, 0, 0, 0])
                self.assertEqual(page.evaluate("document.querySelector('#native').width"), 4)
                self.assertEqual(page.evaluate("document.querySelector('#native').height"), 3)
                server.clear_native()
                page.wait_for_selector("#native", state="hidden")
                frame[0] = obs.blank(settings)
                server.set_native(False)
                page.wait_for_selector("#lyrics", state="hidden")
                frame[0] = dict(obs.blank(settings), text="Reconnected")
                page.wait_for_selector("#lyrics:not([hidden])")
                done.set()
                thread.join(2)
                server.stop()
                page.wait_for_selector("#lyrics", state="hidden", timeout=4000)
                self.assertFalse(errors, errors)
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
