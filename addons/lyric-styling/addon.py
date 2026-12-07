"""Additional lyric styling using the FollowTheLyrics rendering hooks."""

from PyQt6.QtGui import QBrush, QColor

_api = None
_options = {}


def on_enable(api):
    global _api, _options
    _api = api
    _options = api.get_settings()
    api.log("Lyric Styling enabled")


def on_settings_changed(settings):
    global _options
    _options = dict(settings)


def on_disable():
    global _api, _options
    _api = None
    _options = {}


def on_text_style(brush, glow):
    if _options.get("use_custom_color", False):
        color = QColor(_options.get("custom_color", "#b77bff"))
        if color.isValid():
            brush = QBrush(color)
    if _options.get("disable_glow", False):
        glow = 0.0
    return brush, glow


def on_text_effects(painter, path):
    if not _options.get("text_depth", False):
        return
    try:
        depth = max(1, min(8, int(_options.get("depth_px", "3"))))
    except (ValueError, TypeError):
        depth = 3
    for step in range(depth, 0, -1):
        alpha = min(130, 35 + (depth - step) * 18)
        painter.fillPath(
            path.translated(step, step),
            QBrush(QColor(0, 0, 0, alpha)),
        )
