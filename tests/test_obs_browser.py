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
                # Simulate OBS/CEF not exposing custom X-FTL headers.
                # Coordinates and sequence are required in the body itself.
                def strip_headers(route):
                    response = route.fetch()
                    route.fulfill(response=response, headers={
                        k:v for k,v in response.headers.items()
                        if not k.lower().startswith("x-ftl-")
                    })
                page.route("**/frame-v2*", strip_headers)
                server.set_native(True)
                def wait_pixel(x, y, expected):
                    for _ in range(60):
                        actual = page.evaluate(
                            "([x,y]) => Array.from(document.querySelector('#native').getContext('2d').getImageData(x,y,1,1).data)",
                            [x,y])
                        if actual == expected:
                            return
                        page.wait_for_timeout(20)
                    self.fail(f"Pixel at {(x,y)} did not reach {expected}: {actual}")
                server.publish_native(png, (1280,720,60,90), time.monotonic())
                page.wait_for_selector("#native:not([hidden])")
                self.assertTrue(page.locator("#lyrics").is_hidden())
                self.assertEqual(page.evaluate("document.querySelector('#native').width"), 1280)
                self.assertEqual(page.evaluate("document.querySelector('#native').height"), 720)
                wait_pixel(60,90,[255,0,0,255])
                self.assertEqual(page.evaluate("document.querySelector('#native').getBoundingClientRect().width"), 1280)
                # A following lyric on the other side must not be centred,
                # stretched, or leave any remnants at the previous position.
                server.publish_native(png, (1280,720,1100,230), time.monotonic())
                wait_pixel(1100,230,[255,0,0,255])
                wait_pixel(60,90,[0,0,0,0])
                wait_pixel(640,360,[0,0,0,0])
                # The old image-only protocol is deliberately full-size.
                result = page.evaluate("""async () => {
                    const image = await createImageBitmap(await (await fetch("frame")).blob());
                    const c = document.createElement("canvas");
                    c.width=image.width; c.height=image.height;
                    const ctx=c.getContext("2d"); ctx.drawImage(image,0,0);
                    image.close();
                    return [c.width,c.height,...ctx.getImageData(1100,230,1,1).data,
                            ...ctx.getImageData(640,360,1,1).data];
                }""")
                self.assertEqual(result,[1280,720,255,0,0,255,0,0,0,0])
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
