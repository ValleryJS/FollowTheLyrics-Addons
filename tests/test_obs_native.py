"""Integration with actual FTL 2.2.0 and 2.3.0 rendering, not a painting mock."""
import importlib.util
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
import random
import struct
import time
import json
from urllib.request import urlopen

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtGui import QImage, QColor
    from followthelyrics.config import settings
    from followthelyrics.lyrics.model import Line
    from followthelyrics.overlay.window import Overlay
except ImportError:
    if os.environ.get("FTL_NATIVE_TEST") == "1":
        raise
    QApplication = None

ROOT = Path(__file__).resolve().parents[1] / "addons" / "obs-integration"
spec = importlib.util.spec_from_file_location("obs_native_addon", ROOT / "addon.py")
obs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(obs)


@unittest.skipUnless(QApplication, "Requires PyQt6 and FTL source")
class NativeTest(unittest.TestCase):
    def test_edit_templates_and_independent_placement(self):
        app = QApplication.instance() or QApplication([])
        now = [100.0]
        source = Overlay(dict(settings.DEFAULTS, mode="edit", card=False,
                              title_drop="never", particles=False, beat=False,
                              font="Arial"),
                         {"bureau": {}}, None, clock=lambda: now[0],
                         rng=random.Random(3))
        source.timer.stop()
        source.top_timer.stop()
        source.user_hidden = True
        source.in_game = True
        source.on_track(SimpleNamespace(key="templates", title="Example",
                        artist="Example Artist", duration=90, position=0,
                        playing=True, read_at=now[0]))
        source.on_lyrics("templates", [
            Line(0, "Example bright shining words",
                 chars=[(i*.09, (i+1)*.09) for i in range(len("Example bright shining words"))], end=3.0),
            Line(5, "Another example", end=9),
        ])
        source.accent = [QColor(255, 60, 40), QColor(60, 90, 255), QColor(255, 180, 60)]
        renderer = obs.NativeRenderer(source, lambda *args: None)
        display = obs.parse_display(dict(source.cfg, resolution="1280x720",
                                         edit_model="block", edit_side="left"))
        supported = obs.supports_edit_templates(source)
        expected = os.environ.get("FTL_TEST_VERSION")
        if expected in ("v2.2.0", "v2.3.0", "v2.3.1"):
            self.assertEqual(supported, expected != "v2.2.0")
        try:
            def render():
                renderer.sync(display)
                img = renderer.image()
                payload, geometry = renderer.encode_image(img)
                self.assertTrue(payload, display)
                self.assertEqual((img.width(), img.height()), (1280, 720))
                self.assertEqual(img.pixelColor(0, 0).alpha(), 0)
                return img, geometry

            for _ in range(70):
                now[0] += .04
                renderer.sync(display)
            if not supported:
                render()
                self.assertEqual(renderer.widget.cfg["edit_model"], "original")
                self.assertEqual(display["edit_model"], "block")
                return

            images = []
            w = renderer.widget
            for template in ("block", "paper"):
                display["edit_model"] = template
                centers, crops = [], []
                for side in ("left", "center", "right"):
                    display["edit_side"] = side
                    img, geom = render()
                    place = w.cur["place"]
                    self.assertIsNotNone(place.plan)
                    self.assertEqual(w.cfg["edit_model"], template)
                    self.assertEqual(w.cfg["edit_side"], side)
                    centers.append(place.ax)
                    crops.append(geom)
                self.assertLess(centers[0], centers[1])
                self.assertLess(centers[1], centers[2])
                self.assertEqual(centers[1], 640)
                self.assertNotEqual(crops[0], crops[2])
                images.append(img)
                self.assertTrue(source.user_hidden)
                self.assertTrue(source.in_game)
                self.assertNotEqual(source.cfg.get("edit_model"), template)
            self.assertNotEqual(images[0], images[1])

            # A different size for each template must rebuild only the OBS plan.
            for template in ("block", "paper"):
                key = obs.MODEL_SCALES[template]
                display.update(edit_model=template, edit_side="center")
                render()
                old_plan = w.cur["place"].plan
                old_width = w.cur["place"].rect.width()
                display[key] = .45
                render()
                self.assertIsNot(w.cur["place"].plan, old_plan)
                self.assertLess(w.cur["place"].rect.width(), old_width)
                self.assertEqual(w.cfg[key], .45)
                self.assertEqual(source.cfg.get(key, 1.0), 1.0)
                display[key] = 1.0

            display.update(edit_model="block", edit_side="left", block_album=False)
            flat, _ = render()
            plan = w.cur["place"].plan
            display["block_album"] = True
            album, _ = render()
            self.assertIs(w.cur["place"].plan, plan)
            self.assertNotEqual(flat, album)
            self.assertFalse(source.cfg["block_album"])
            display["tilt"] = not display["tilt"]
            tilted, _ = render()
            self.assertIs(w.cur["place"].plan, plan)
            self.assertNotEqual(album, tilted)

            now[0] += 3.4
            render()
            self.assertEqual(w.cur["idx"], 1)
            display["edit_model"] = "paper"
            render()
            self.assertEqual(w.cur["idx"], 1)
            self.assertFalse(w.exiting)
            self.assertIsNotNone(w.cur["place"].plan)
            display["edit_model"] = "original"
            renderer.sync(display)
            # Original starts an entrance tween when the layout is rebuilt.
            for _ in range(10):
                now[0] += .04
                renderer.sync(display)
            render()
            self.assertIsNone(w.edit_model())
        finally:
            renderer.close()
            source.deleteLater()
            app.processEvents()

    def test_native_modes_while_desktop_hidden(self):
        app = QApplication.instance() or QApplication([])
        now = [100.0]
        source = Overlay(dict(settings.DEFAULTS, card=False, title_drop="never",
                              style="karaoke", particles=False, font="Arial"),
                         {"bureau": {}}, None, clock=lambda: now[0],
                         rng=random.Random(3))
        source.timer.stop()
        source.top_timer.stop()
        source.resize(960, 540)
        source.user_hidden = True
        source.in_game = True
        source.on_track(SimpleNamespace(key="sample", title="Example",
                        artist="Example Artist", duration=90, position=0,
                        playing=True, read_at=now[0]))
        source.on_lyrics("sample", [
            Line(0, "Example line", chars=[(i*.2, (i+1)*.2) for i in range(12)], end=2.4),
            Line(5, "Another example", end=9),
        ])
        server = obs.LoopbackSource(0, "native-test", {})
        server.publish(obs.blank(obs.parse_settings({})))
        server.set_native(True)
        renderer = obs.NativeRenderer(source, server.publish_native)
        display = obs.parse_display(dict(source.cfg, resolution="1280x720", fps=60))
        try:
            pictures = []
            for mode in ("classic", "typewriter", "edit"):
                display["mode"] = mode
                display["position"] = "right"
                renderer.sync(display)
                for _ in range(12):
                    now[0] += .04
                    renderer.sync(display)
                img = renderer.image()
                self.assertEqual((img.width(), img.height()), (1280, 720))
                self.assertEqual(img.pixelColor(0, 0).alpha(), 0)
                data = img.constBits()
                data.setsize(img.sizeInBytes())
                pixels = bytes(data)
                self.assertGreater(sum(a > 0 for a in pixels[3::4]), 50, mode)
                pictures.append(pixels)
                self.assertEqual(renderer.widget.cfg["mode"], mode)
                self.assertEqual(renderer.widget.cfg["position"], "right")
                self.assertFalse(renderer.widget.isVisible())
                self.assertTrue(source.user_hidden)
                self.assertTrue(source.in_game)
                self.assertFalse(source.isVisible())
            self.assertEqual(len(set(pictures)), 3)
            # Edit's actual side perspective differs without rerandomizing the
            # current line. Put its placement on the left for a deterministic test.
            placement = renderer.widget.cur["place"]
            placement.align = "left"
            placement.ax = 160
            placement.tilt = 30
            display["tilt"] = False
            renderer.sync(display)
            flat = renderer.image()
            display["tilt"] = True
            renderer.sync(display)
            tilted = renderer.image()
            self.assertIs(renderer.widget.cur["place"], placement)
            self.assertNotEqual(flat, tilted)
            source.cfg.update(mode="typewriter", tilt=False, position="center", scale=.7)
            renderer.sync(display)
            self.assertEqual(renderer.widget.cfg["mode"], "edit")
            self.assertTrue(renderer.widget.cfg["tilt"])
            self.assertEqual(renderer.widget.cfg["position"], "right")
            # Verify real encoded/cropped PNG arrives over HTTP, correctly placed.
            renderer.submit()
            deadline = time.monotonic()+3
            while renderer.result is None and time.monotonic()<deadline:
                time.sleep(.01)
            self.assertIsNotNone(renderer.result, renderer.error)
            with urlopen(server.url+"frame-v2", timeout=2) as response:
                self.assertEqual(response.headers["Content-Type"], "application/octet-stream")
                body = response.read()
                magic, seq, width, height, x, y = struct.unpack(">4sIIIII", body[:24])
                self.assertEqual((magic,width,height),(b"FTL2",1280,720))
                cropped = QImage.fromData(body[24:], "PNG")
                self.assertFalse(cropped.isNull())
                self.assertLess(cropped.width()*cropped.height(), 1280*720)
                self.assertLessEqual(x+cropped.width(),1280)
                self.assertLessEqual(y+cropped.height(),720)
            # A still-open v1.1/v1.2 source must receive the full canvas even
            # when it ignores or cannot see custom HTTP geometry headers.
            with urlopen(server.url+"frame", timeout=2) as response:
                self.assertEqual(response.headers["Content-Type"], "image/png")
                full = QImage.fromData(response.read(), "PNG")
                self.assertEqual((full.width(), full.height()), (1280,720))
                self.assertEqual(response.headers["X-FTL-Offset"], "0,0")
                self.assertEqual(full.pixelColor(0,0).alpha(), 0)
                # Compare alpha at every sampled point in the crop, including
                # transparent pixels, to ensure position and scale are unchanged.
                for dy in range(0,cropped.height(),7):
                    for dx in range(0,cropped.width(),7):
                        self.assertEqual(full.pixelColor(x+dx,y+dy).alpha(),
                                         cropped.pixelColor(dx,dy).alpha())
            # Mode and placement change without touching FTL's own configuration.
            display.update(mode="classic", position="left", scale=1.4, offset_ms=250)
            renderer.sync(display)
            self.assertEqual(renderer.widget.cfg["scale"], 1.4)
            self.assertEqual(renderer.widget.cfg["offset"], .25)
            self.assertEqual(source.cfg["offset"], 0)
            self.assertEqual(renderer.widget.cur["place"].align, "left")
            # Pause fades exactly as in the actual FTL renderer.
            source.playing = False
            for _ in range(30):
                now[0] += .1
                renderer.sync(display)
            img = renderer.image()
            data = img.constBits()
            data.setsize(img.sizeInBytes())
            self.assertFalse(any(bytes(data)[3::4]))
            self.assertEqual(renderer.encode_image(img), (b"", ()))
        finally:
            renderer.close()
            server.stop()
            source.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
