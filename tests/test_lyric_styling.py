"""Smoke tests for Lyric Styling rendering hooks and package metadata."""

import importlib.util
import json
from pathlib import Path

from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QBrush, QColor, QFont, QGuiApplication, QImage, QPainter, QPainterPath

SOURCE = Path(__file__).resolve().parents[1] / "addons" / "lyric-styling"


def test_manifest_inline_settings():
    manifest = json.loads((SOURCE / "manifest.json").read_text())
    assert manifest["id"] == "lyric-styling"
    settings = {item["key"]: item for item in manifest["settings"]}
    assert settings["custom_color"]["placement"] == "style.colors"
    assert settings["custom_color"]["active_setting"] == "use_custom_color"
    assert settings["use_custom_color"]["hidden"] is True
    assert settings["disable_glow"]["placement"] == "style.animation"


def test_render_hooks():
    spec = importlib.util.spec_from_file_location(
        "lyric_styling_test", SOURCE / "addon.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class API:
        def get_settings(self):
            return {
                "use_custom_color": False,
                "custom_color": "#ab23cd",
                "disable_glow": False,
                "text_depth": False,
            }

        def log(self, message):
            pass

    module.on_enable(API())
    brush, glow = module.on_text_style(QBrush(QColor("white")), 1.0)
    assert brush.color() == QColor("white")
    assert glow == 1.0

    module.on_settings_changed(
        {
            "use_custom_color": True,
            "custom_color": "#ab23cd",
            "disable_glow": True,
            "text_depth": True,
            "depth_px": "3",
        }
    )
    brush, glow = module.on_text_style(QBrush(QColor("white")), 1.0)
    assert brush.color() == QColor("#ab23cd")
    assert glow == 0.0

    app = QGuiApplication.instance() or QGuiApplication([])
    canvas = QImage(200, 80, QImage.Format.Format_ARGB32)
    canvas.fill(QColor("transparent"))
    path = QPainterPath()
    path.addText(QPointF(5, 50), QFont("DejaVu Sans", 24), "Hi")
    painter = QPainter(canvas)
    module.on_text_effects(painter, path)
    painter.end()
    assert any(
        canvas.pixelColor(x, y).alpha() > 0
        for y in range(canvas.height())
        for x in range(canvas.width())
    )
    module.on_disable()
    assert app is not None
