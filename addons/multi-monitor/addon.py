"""Multi-Monitor screen presets for FollowTheLyrics.

Uses screen-choice, layout and optional widget hooks without patching
native controls or adding a separate settings tab.
"""

import base64
import binascii
import json
from hashlib import sha256

from PyQt6.QtCore import QRect

_PREFIX = "multi-monitor:"
_ALL = _PREFIX + "all"
_CUSTOM = _PREFIX + "custom:"
_PickerClass = None
_api = None


def on_enable(api):
    global _api
    _api = api
    api.log("Multi-Monitor screen presets enabled")


def on_disable():
    global _api
    _api = None


def _screen_keys(screens):
    """Match the native picker keys, including duplicate screen names."""
    keys = []
    counts = {}
    for screen in screens:
        key = screen.serialNumber() or screen.name()
        number = counts.get(key, 0)
        counts[key] = number + 1
        keys.append(f"{key}#{number + 1}" if number else key)
    return keys


def _ordered(screens):
    """Use desktop geometry rather than Qt's enumeration order."""
    return sorted(
        range(len(screens)),
        key=lambda index: (
            screens[index].geometry().x(),
            screens[index].geometry().y(),
            index,
        ),
    )


def _pair_id(left, right):
    # Sort stable native screen identifiers so a reordering does not
    # invalidate a saved selection.
    encoded = "\0".join(sorted((left, right))).encode("utf-8")
    return _PREFIX + "pair-" + sha256(encoded).hexdigest()[:16]


def _pair_presets(screens):
    keys = _screen_keys(screens)
    order = _ordered(screens)
    presets = {}
    for first, second in zip(order, order[1:]):
        if first == second:
            continue
        presets[_pair_id(keys[first], keys[second])] = (first, second)
    return presets


def _label(screen, index):
    name = (screen.model() or screen.name() or "").strip()
    if not name:
        name = "Display"
    if len(name) > 20:
        name = name[:19].rstrip() + "…"
    return f"{name} {index + 1}"


def on_screen_choices(choices, screens):
    """Append presets to the built-in Display > Screen selector."""
    if len(screens) < 2:
        return

    choices[_ALL] = f"Span all ({len(screens)})"
    # Two displays: 'All' already represents their only pair.
    if len(screens) == 2:
        return

    order = _ordered(screens)
    labels = {
        index: _label(screens[index], position)
        for position, index in enumerate(order)
    }
    for choice, (first, second) in _pair_presets(screens).items():
        choices[choice] = f"Span {labels[first]} + {labels[second]}"



def _encode_selection(keys):
    """Persist native display identifiers rather than enumeration indexes."""
    ordered = sorted(set(keys))
    if len(ordered) == 1:
        return ordered[0]
    payload = json.dumps(ordered, ensure_ascii=False, separators=(",", ":"))
    encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    return _CUSTOM + encoded.rstrip("=")


def _decode_selection(screens, selection):
    keys = _screen_keys(screens)
    if selection in keys:
        return {selection}
    if selection == _ALL:
        return set(keys)
    pair = _pair_presets(screens).get(selection)
    if pair:
        return {keys[index] for index in pair}
    if not isinstance(selection, str) or not selection.startswith(_CUSTOM):
        return set()
    token = selection[len(_CUSTOM):]
    if len(token) > 4096:
        return set()
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        saved = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError, binascii.Error):
        return set()
    if (
        not isinstance(saved, list)
        or len(saved) < 2
        or len(saved) != len(set(x for x in saved if isinstance(x, str)))
        or any(not isinstance(value, str) or value not in keys for value in saved)
    ):
        return set()
    return set(saved)


def screen_picker_widget(screens, selection, on_select):
    """Supply a clickable Qt diagram in place of the standard segmented picker."""
    if len(screens) < 2:
        return None

    global _PickerClass
    if _PickerClass is None:
        from PyQt6.QtCore import QRectF, Qt
        from PyQt6.QtGui import QColor, QFont, QPainter, QPen
        from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

        class Diagram(QWidget):
            def __init__(self, owner):
                super().__init__(owner)
                self.owner = owner
                self.setMinimumSize(380, 185)
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                self.targets = []

            def _positions(self):
                geometries = [screen.geometry() for screen in self.owner.screens]
                left = min(rect.x() for rect in geometries)
                top = min(rect.y() for rect in geometries)
                right = max(rect.x() + rect.width() for rect in geometries)
                bottom = max(rect.y() + rect.height() for rect in geometries)
                width = max(1, right - left)
                height = max(1, bottom - top)
                available = self.rect().adjusted(12, 12, -12, -12)
                scale = min(available.width() / width, available.height() / height)
                xpad = (available.width() - width * scale) / 2
                ypad = (available.height() - height * scale) / 2
                return [
                    QRectF(
                        available.left() + xpad + (rect.x() - left) * scale,
                        available.top() + ypad + (rect.y() - top) * scale,
                        max(1, rect.width() * scale),
                        max(1, rect.height() * scale),
                    )
                    for rect in geometries
                ]

            def paintEvent(self, _event):
                painter = QPainter(self)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.fillRect(self.rect(), QColor("#17141e"))
                painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
                self.targets = self._positions()
                keys = _screen_keys(self.owner.screens)
                for index, rect in enumerate(self.targets):
                    selected = keys[index] in self.owner.selected
                    painter.setBrush(QColor("#5b3b91" if selected else "#33303b"))
                    painter.setPen(
                        QPen(QColor("#b69aff" if selected else "#777280"), 2)
                    )
                    painter.drawRoundedRect(rect, 7, 7)
                    painter.setPen(QColor("#ffffff"))
                    painter.drawText(
                        rect,
                        Qt.AlignmentFlag.AlignCenter,
                        str(index + 1),
                    )
                    if selected:
                        painter.setPen(QColor("#d7c3ff"))
                        painter.drawText(
                            rect.adjusted(0, 0, -7, -5),
                            Qt.AlignmentFlag.AlignRight |
                            Qt.AlignmentFlag.AlignBottom,
                            "✓",
                        )
                painter.end()

            def mousePressEvent(self, event):
                for index, rect in enumerate(self.targets):
                    if rect.contains(event.position()):
                        self.owner.toggle(index)
                        break
                super().mousePressEvent(event)

        class ScreenPicker(QWidget):
            def __init__(self, current_screens, current, on_change):
                super().__init__()
                self.screens = list(current_screens)
                self.on_change = on_change
                self.selected = set()
                layout = QVBoxLayout(self)
                layout.setContentsMargins(0, 0, 0, 0)
                layout.setSpacing(9)
                header = QLabel("Click a display to include it in the lyrics overlay")
                header.setWordWrap(True)
                layout.addWidget(header)
                self.diagram = Diagram(self)
                layout.addWidget(self.diagram)
                controls = QHBoxLayout()
                controls.setSpacing(8)
                self.status = QLabel()
                controls.addWidget(self.status, 1)
                all_button = QPushButton("All displays")
                all_button.clicked.connect(self.select_all)
                controls.addWidget(all_button)
                layout.addLayout(controls)
                self.set_value(current)

            def set_value(self, value):
                keys = _screen_keys(self.screens)
                requested = _decode_selection(self.screens, value)
                if not requested:
                    requested = {keys[0]}
                if requested != self.selected:
                    self.selected = requested
                self.status.setText(
                    f"{len(self.selected)} of {len(self.screens)} selected"
                )
                self.diagram.update()

            def toggle(self, index):
                keys = _screen_keys(self.screens)
                key = keys[index]
                new = set(self.selected)
                if key in new:
                    if len(new) == 1:
                        return
                    new.remove(key)
                else:
                    new.add(key)
                self._choose(new)

            def select_all(self):
                self._choose(set(_screen_keys(self.screens)))

            def _choose(self, keys):
                self.selected = keys
                self.status.setText(
                    f"{len(keys)} of {len(self.screens)} selected"
                )
                self.diagram.update()
                self.on_change(_encode_selection(keys))

        _PickerClass = ScreenPicker
    return _PickerClass(screens, selection, on_select)

def on_screen_layout(screens, selection):
    """Return a virtual rectangle and per-screen areas for a chosen preset.

    The areas are in virtual-window-local coordinates, matching bounds.
    Unselected screens use empty rects to preserve screen-list indexing.
    """
    if not isinstance(selection, str) or not selection.startswith(_PREFIX):
        return None
    if len(screens) < 2:
        return None

    keys = _screen_keys(screens)
    selected = _decode_selection(screens, selection)
    if not selected or len(selected) < 2:
        return None
    included = {index for index, key in enumerate(keys) if key in selected}

    rects = [QRect(screen.geometry()) for screen in screens]
    if any(rects[index].isEmpty() for index in included):
        return None

    bounds = None
    for index in sorted(included):
        bounds = (
            QRect(rects[index])
            if bounds is None
            else bounds.united(rects[index])
        )

    if bounds is None or bounds.isEmpty():
        return None

    areas = []
    for index, rect in enumerate(rects):
        if index not in included:
            areas.append(QRect())
            continue
        local = QRect(rect)
        local.translate(-bounds.x(), -bounds.y())
        areas.append(local)
    return bounds, areas
