"""Exercise the addon lifecycle and OBS tab using an actual offscreen Qt app."""
import importlib.util
import os
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.request import urlopen
import json

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtWidgets import (QApplication, QWidget, QPushButton, QLineEdit, QComboBox,
                                 QAbstractButton, QSlider, QListWidget, QScrollArea)
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
except ImportError:
    QApplication = None

if QApplication:
    try:
        from followthelyrics.ui import widgets as ftl_widgets
        from followthelyrics.ui.panel import Card, button
        HOST_UI = SimpleNamespace(Card=Card, button=button, widgets=ftl_widgets)
    except ImportError:
        if os.environ.get("FTL_NATIVE_TEST") == "1":
            raise
        HOST_UI = None

ROOT = Path(__file__).resolve().parents[1] / "addons" / "obs-integration"
spec = importlib.util.spec_from_file_location("obs_qt_addon", ROOT / "addon.py")
obs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(obs)


@unittest.skipUnless(QApplication, "PyQt6 is not installed")
class QtLifecycleTest(unittest.TestCase):
    def test_enable_tab_hide_desktop_and_disable(self):
        app = QApplication.instance() or QApplication([])

        class Overlay(QWidget):
            # Reproduce FTL's observed read-only overlay model contract.
            def __init__(self):
                super().__init__()
                self.track = SimpleNamespace(duration=10)
                self.state = "ok"
                self.lines = [SimpleNamespace(text="Sample", chars=None, end=3)]
                self.times = [1]
                self.playing = True
                self.user_hidden = False
                self.in_game = False

            def position(self):
                return 1.5

            def raw_position(self):
                return 1.5

        Overlay.__module__ = "followthelyrics.overlay.window"
        overlay = Overlay()
        panel = QWidget()
        panel.app = SimpleNamespace(
            overlay=overlay,
            set_visible=lambda visible: setattr(overlay, "user_hidden", not visible)
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as folder:
            api = SimpleNamespace(
                get_settings=lambda: {"port":str(port)},
                data_dir=Path(folder), log=lambda message: None,
            )
            obs.on_enable(api)
            self.addCleanup(obs.on_disable)
            obs.service.tick()
            self.assertIs(obs.service.overlay, overlay)
            self.assertIsNotNone(obs.service.server, obs.service.error)
            root = obs.tab_widgets(HOST_UI)[0]
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(root)
            scroll.resize(850, 660)
            scroll.show()
            app.processEvents()
            self.assertEqual(root.findChildren(QComboBox), [])
            self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
            line = root.findChild(QLineEdit, "obs_url")
            tilt = root.findChild(QAbstractButton, "obs_tilt")
            block_album = root.findChild(QAbstractButton, "obs_block_album")
            stack = root.findChild(QAbstractButton, "obs_stack")
            legacy = root.findChild(QAbstractButton, "obs_legacy")
            scale = root.findChild(QSlider, "obs_scale")
            side = root.findChild(QWidget, "obs_position")

            def card(key, value):
                return root.findChild(QAbstractButton, f"obs_{key}_{value}")

            def segment(key, value):
                widget = root.findChild(QWidget, "obs_" + key)
                if hasattr(widget, "seg_rect"):
                    pos = widget.seg_rect(widget.keys.index(value)).center().toPoint()
                    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=pos)
                else:
                    widget.buttons[value].click()
                app.processEvents()

            if HOST_UI:
                self.assertIsInstance(card("mode", "classic"), ftl_widgets.ModeCard)
                self.assertIsInstance(card("color", "album"), ftl_widgets.ColorCard)
                self.assertIsInstance(tilt, ftl_widgets.Toggle)
                self.assertIsInstance(side, ftl_widgets.Segmented)
                self.assertIsInstance(root.findChild(QWidget, "obs_section_mode"), Card)

            card("mode", "edit").click()
            tilt.setChecked(False)
            self.assertFalse(obs.service.display["tilt"])
            card("mode", "classic").click()
            self.assertTrue(tilt.isHidden() or not tilt.isVisible())
            self.assertTrue(card("mode", "classic").isChecked())
            card("mode", "edit").click()
            self.assertTrue(tilt.isVisible())
            self.assertFalse(tilt.isChecked())
            self.assertFalse(card("edit_model", "block").isEnabled())  # Older host
            # The tab recognises 2.3's real native renderer capability.
            overlay.edit_model = lambda: None
            overlay.draw_model = lambda *args: None
            card("mode", "classic").click()
            card("mode", "edit").click()
            self.assertTrue(card("edit_model", "block").isEnabled())
            self.assertTrue(card("edit_model", "block").isVisible())
            card("edit_model", "block").click()
            self.assertTrue(side.isVisible())
            self.assertTrue(block_album.isVisible())
            self.assertTrue(tilt.isVisible())
            self.assertFalse(stack.isVisible())
            self.assertEqual(scale.minimum(), 30)
            scale.setValue(45)
            self.assertEqual(obs.service.display["block_scale"], .45)
            self.assertEqual(obs.service.display["scale"], 1.0)
            segment("position", "left")
            block_album.setChecked(True)
            card("edit_model", "paper").click()
            self.assertFalse(tilt.isVisible())
            self.assertFalse(block_album.isVisible())
            self.assertEqual(obs.service.display["edit_side"], "left")
            self.assertTrue(obs.service.display["block_album"])
            scale.setValue(60)
            self.assertEqual(obs.service.display["paper_scale"], .6)
            card("edit_model", "block").click()
            self.assertEqual(scale.value(), 45)
            card("edit_model", "original").click()
            self.assertTrue(tilt.isVisible())
            self.assertTrue(stack.isVisible())
            self.assertFalse(side.isVisible())
            self.assertEqual(scale.minimum(), 70)
            self.assertEqual(scale.value(), 100)
            legacy.click()
            self.assertEqual(obs.service.display["mode"], "legacy")
            self.assertFalse(card("mode", "edit").isChecked())
            legacy.click()
            self.assertEqual(obs.service.display["mode"], "edit")
            self.assertTrue(card("mode", "edit").isChecked())
            segment("resolution", "1080x1920")
            self.assertEqual(obs.service.display["resolution"], "1080x1920")
            segment("fps", "30")
            self.assertEqual(obs.timer.interval(), 33)
            card("color", "white").click()
            self.assertEqual(obs.service.display["color"], "white")
            font_list = root.findChild(QListWidget, "obs_font")
            self.assertGreater(font_list.count(), 0)
            saved = json.loads((Path(folder)/"obs-display.json").read_text())
            self.assertEqual(saved["fps"], 30)
            self.assertEqual(saved["block_scale"], .45)
            self.assertEqual(saved["paper_scale"], .6)
            self.assertFalse(saved["tilt"])
            self.assertEqual(line.text(), obs.service.server.url)
            hide = next(button for button in root.findChildren(QPushButton)
                        if button.text() == "Hide desktop lyrics")
            self.assertTrue(hide.isEnabled())
            hide.click()
            self.assertTrue(overlay.user_hidden)
            self.assertEqual(hide.text(), "Show desktop lyrics")
            obs.service.tick()
            with urlopen(line.text()+"state", timeout=2) as res:
                self.assertEqual(json.load(res)["text"], "Sample")
            hide.click()
            self.assertFalse(overlay.user_hidden)
            server = obs.service.server
            obs.on_disable()
            self.assertFalse(server.thread.is_alive())
            self.assertIsNone(obs.timer)
            with self.assertRaises(OSError):
                with socket.create_connection(("127.0.0.1", port), timeout=.5):
                    pass
            scroll.close()
            scroll.deleteLater()
        panel.deleteLater()
        overlay.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
