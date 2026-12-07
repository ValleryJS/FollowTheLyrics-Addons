"""Standalone tests for the multi-monitor add-on without a Qt installation."""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


class Rect:
    def __init__(self, *values):
        if not values:
            self.data = (0, 0, 0, 0)
        elif len(values) == 1 and isinstance(values[0], Rect):
            self.data = values[0].data
        else:
            self.data = tuple(values)

    def x(self):
        return self.data[0]

    def y(self):
        return self.data[1]

    def isEmpty(self):
        return self.data[2] <= 0 or self.data[3] <= 0

    def united(self, other):
        x1 = min(self.data[0], other.data[0])
        y1 = min(self.data[1], other.data[1])
        x2 = max(self.data[0] + self.data[2], other.data[0] + other.data[2])
        y2 = max(self.data[1] + self.data[3], other.data[1] + other.data[3])
        return Rect(x1, y1, x2 - x1, y2 - y1)

    def translate(self, x, y):
        a, b, w, h = self.data
        self.data = (a + x, b + y, w, h)


class Screen:
    def __init__(self, name, x, y, w, h, serial=""):
        self._name = name
        self._serial = serial
        self._geometry = Rect(x, y, w, h)

    def serialNumber(self):
        return self._serial

    def model(self):
        return self._name

    def name(self):
        return self._name

    def geometry(self):
        return self._geometry


def load_addon():
    qt = types.ModuleType("PyQt6")
    core = types.ModuleType("PyQt6.QtCore")
    core.QRect = Rect
    qt.QtCore = core
    source = (
        Path(__file__).resolve().parents[1]
        / "addons"
        / "multi-monitor"
        / "addon.py"
    )
    spec = importlib.util.spec_from_file_location("multi_monitor_test", source)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"PyQt6": qt, "PyQt6.QtCore": core}):
        spec.loader.exec_module(module)
    return module


class MultiMonitorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addon = load_addon()

    def setUp(self):
        self.screens = [
            Screen("Left", -1920, 0, 1920, 1080, "L"),
            Screen("Main", 0, 0, 2560, 1440, "M"),
            Screen("Top", 0, -900, 1600, 900, "T"),
            Screen("Right", 2560, 50, 1920, 1080, "R"),
        ]

    def test_native_options_are_preserved(self):
        choices = {"native-screen": "A single monitor"}
        self.addon.on_screen_choices(choices, self.screens)
        self.assertEqual(choices["native-screen"], "A single monitor")
        self.assertIn("multi-monitor:all", choices)
        self.assertEqual(len(choices), 5)

    def test_all_spanning_preserves_negative_coordinates(self):
        bounds, areas = self.addon.on_screen_layout(
            self.screens, "multi-monitor:all"
        )
        self.assertEqual(bounds.data, (-1920, -900, 6400, 2340))
        self.assertEqual(areas[0].data, (0, 900, 1920, 1080))
        self.assertEqual(areas[2].data, (1920, 0, 1600, 900))
        self.assertEqual(len(areas), 4)

    def test_pair_has_two_nonempty_screen_areas(self):
        choices = {}
        self.addon.on_screen_choices(choices, self.screens)
        pair_id = next(
            key for key in choices if key.startswith("multi-monitor:pair-")
        )
        bounds, areas = self.addon.on_screen_layout(self.screens, pair_id)
        self.assertFalse(bounds.isEmpty())
        self.assertEqual(sum(not area.isEmpty() for area in areas), 2)

    def test_reorder_keeps_pair_ids(self):
        choices_before = {}
        choices_after = {}
        self.addon.on_screen_choices(choices_before, self.screens)
        self.addon.on_screen_choices(
            choices_after,
            list(reversed(self.screens)),
        )
        self.assertEqual(set(choices_before), set(choices_after))

    def test_missing_pair_falls_back_to_native(self):
        choices = {}
        self.addon.on_screen_choices(choices, self.screens)
        pair_id = next(
            key for key in choices if key.startswith("multi-monitor:pair-")
        )
        self.assertIsNone(
            self.addon.on_screen_layout([self.screens[-1]], pair_id)
        )
        self.assertIsNone(self.addon.on_screen_layout(self.screens, "unknown"))

    def test_custom_multi_selection_round_trips(self):
        keys = self.addon._screen_keys(self.screens)
        chosen = {keys[0], keys[2], keys[3]}
        selection = self.addon._encode_selection(chosen)
        self.assertEqual(
            self.addon._decode_selection(self.screens, selection), chosen
        )
        bounds, areas = self.addon.on_screen_layout(self.screens, selection)
        self.assertEqual(bounds.data, (-1920, -900, 6400, 1980))
        self.assertEqual(sum(not area.isEmpty() for area in areas), 3)

    def test_custom_selection_stays_stable_after_reorder(self):
        keys = self.addon._screen_keys(self.screens)
        selection = self.addon._encode_selection({keys[0], keys[2]})
        expected = self.addon._decode_selection(self.screens, selection)
        self.assertEqual(
            expected,
            self.addon._decode_selection(
                list(reversed(self.screens)), selection
            ),
        )

    def test_custom_selection_falls_back_when_screen_disconnected(self):
        keys = self.addon._screen_keys(self.screens)
        selection = self.addon._encode_selection({keys[0], keys[2]})
        available = [self.screens[0], self.screens[1]]
        self.assertEqual(
            self.addon._decode_selection(available, selection), set()
        )
        self.assertIsNone(self.addon.on_screen_layout(available, selection))

    def test_corrupted_selection_does_not_crash(self):
        self.assertEqual(
            self.addon._decode_selection(
                self.screens, "multi-monitor:custom:notvalid!"
            ),
            set(),
        )

    def test_only_one_combination_with_two_screens(self):
        choices = {}
        self.addon.on_screen_choices(choices, self.screens[:2])
        self.assertEqual(choices, {"multi-monitor:all": "Span all (2)"})

    def test_single_screen_has_no_extra_choices(self):
        choices = {"native": "Native"}
        self.addon.on_screen_choices(choices, self.screens[:1])
        self.assertEqual(choices, {"native": "Native"})
        self.assertIsNone(
            self.addon.on_screen_layout(self.screens[:1], "multi-monitor:all")
        )


if __name__ == "__main__":
    unittest.main()
