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
    from PyQt6.QtWidgets import QApplication, QWidget, QPushButton, QLineEdit, QComboBox, QCheckBox
except ImportError:
    QApplication = None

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
            widgets = obs.tab_widgets(None)
            root = widgets[0]
            line = root.findChild(QLineEdit, "obs_url")
            mode = root.findChild(QComboBox, "obs_mode")
            tilt = root.findChild(QCheckBox, "obs_tilt")
            mode.setCurrentIndex(mode.findData("edit"))
            tilt.setChecked(False)
            self.assertFalse(obs.service.display["tilt"])
            mode.setCurrentIndex(mode.findData("classic"))
            self.assertFalse(tilt.isEnabled())
            mode.setCurrentIndex(mode.findData("edit"))
            self.assertTrue(tilt.isEnabled())
            self.assertFalse(tilt.isChecked())
            template = root.findChild(QComboBox, "obs_edit_model")
            side = root.findChild(QComboBox, "obs_edit_side")
            block_album = root.findChild(QCheckBox, "obs_block_album")
            stack = root.findChild(QCheckBox, "obs_stack")
            self.assertFalse(template.isEnabled())  # Older host
            self.assertFalse(side.isEnabled())
            # The tab recognises the 2.3 native renderer's capabilities.
            overlay.edit_model = lambda: None
            overlay.draw_model = lambda *args: None
            obs.service.set_display({"mode": "classic"})
            mode.setCurrentIndex(mode.findData("classic"))
            mode.setCurrentIndex(mode.findData("edit"))
            self.assertTrue(template.isEnabled())
            template.setCurrentIndex(template.findData("block"))
            self.assertTrue(side.isEnabled())
            self.assertTrue(block_album.isEnabled())
            self.assertTrue(tilt.isEnabled())
            self.assertFalse(stack.isEnabled())
            side.setCurrentIndex(side.findData("left"))
            block_album.setChecked(True)
            template.setCurrentIndex(template.findData("paper"))
            self.assertFalse(tilt.isEnabled())
            self.assertFalse(block_album.isEnabled())
            self.assertEqual(obs.service.display["edit_side"], "left")
            self.assertTrue(obs.service.display["block_album"])
            template.setCurrentIndex(template.findData("original"))
            self.assertTrue(tilt.isEnabled())
            self.assertTrue(stack.isEnabled())
            self.assertFalse(side.isEnabled())
            fps = root.findChild(QComboBox, "obs_fps")
            fps.setCurrentIndex(fps.findData(30))
            self.assertEqual(obs.timer.interval(), 33)
            saved = json.loads((Path(folder)/"obs-display.json").read_text())
            self.assertEqual(saved["fps"], 30)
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
            root.deleteLater()
        panel.deleteLater()
        overlay.deleteLater()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
