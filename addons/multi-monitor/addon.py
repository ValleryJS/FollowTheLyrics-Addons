"""Multi-Monitor screen presets for FollowTheLyrics.

Uses the application screen-choice and screen-layout hooks. No UI patching,
new tabs, configuration migration or private widget access is required.
"""

from hashlib import sha256

from PyQt6.QtCore import QRect

_PREFIX = "multi-monitor:"
_ALL = _PREFIX + "all"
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


def on_screen_layout(screens, selection):
    """Return a virtual rectangle and per-screen areas for a chosen preset.

    The areas are in virtual-window-local coordinates, matching bounds.
    Unselected screens use empty rects to preserve screen-list indexing.
    """
    if not isinstance(selection, str) or not selection.startswith(_PREFIX):
        return None
    if len(screens) < 2:
        return None

    if selection == _ALL:
        included = set(range(len(screens)))
    else:
        pair = _pair_presets(screens).get(selection)
        if pair is None:
            # Disconnected or renamed monitor: let the native picker fall
            # back to the primary screen.
            return None
        included = set(pair)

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
