"""Integration with the actual FTL 2.2.0 renderer, not a mock of its painting."""
import importlib.util
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
import random

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtWidgets import QApplication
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
        renderer = obs.NativeRenderer(source)
        try:
            pictures = []
            for mode in ("classic", "typewriter", "edit"):
                source.cfg["mode"] = mode
                source.cfg["position"] = "right"
                renderer.sync()
                for _ in range(12):
                    now[0] += .04
                    renderer.sync()
                img = renderer.image()
                self.assertEqual((img.width(), img.height()), (960, 540))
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
            # Changing styling/placement is reflected without a restart.
            source.cfg.update(mode="classic", position="left", scale=1.4)
            renderer.sync(250)
            self.assertEqual(renderer.widget.cfg["scale"], 1.4)
            self.assertEqual(renderer.widget.cfg["offset"], .25)
            self.assertEqual(source.cfg["offset"], 0)
            self.assertEqual(renderer.widget.cur["place"].align, "left")
            # Pause fades as in the actual FTL renderer.
            source.playing = False
            for _ in range(30):
                now[0] += .1
                renderer.sync()
            img = renderer.image()
            self.assertEqual(img.pixelColor(0, 0).alpha(), 0)
            data = img.constBits()
            data.setsize(img.sizeInBytes())
            self.assertFalse(any(bytes(data)[3::4]))
        finally:
            renderer.close()
            source.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
