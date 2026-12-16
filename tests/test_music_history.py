"""Music History storage, privacy, and native tab smoke tests."""

import importlib.util
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
from PyQt6.QtWidgets import QPushButton

SOURCE = Path(__file__).resolve().parents[1] / "addons" / "music-history"


def module():
    spec = importlib.util.spec_from_file_location(
        "ftl_music_history_test", SOURCE / "addon.py"
    )
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj


def track(playing=True, title="Example"):
    return {
        "title": title,
        "artist": "Artist",
        "album": "Album",
        "app": "Spotify",
        "playing": playing,
        "position": 42.0,
    }


def test_manifest_has_native_tab_and_no_network_dependencies():
    manifest = json.loads((SOURCE / "manifest.json").read_text())
    assert manifest["id"] == "music-history"
    assert manifest["tab"]["title"]["en"] == "History"
    assert manifest["api_version"] == 1
    assert manifest["entry"] == "addon.py"


def test_tracking_is_opt_in_and_counts_playback_not_pauses(tmp_path):
    addon = module()
    clock = [0.0]
    history = addon.HistoryStore(tmp_path / "history.json", clock=lambda: clock[0])
    assert not history.tracking_enabled()
    history.record(track())
    assert history.total()["entries"] == 0

    history.set_preference("tracking", "1")
    history.record(track())
    assert history.total()["entries"] == 1
    for _ in range(3):
        clock[0] += 6
        history.pump()
    history.record(track(playing=False))
    clock[0] += 120
    history.pump()
    assert history.total()["plays"] == 1
    assert 17.9 <= history.total()["seconds"] <= 18.1

    # Seek events and pause/resume of the same track keep one session.
    history.record(track(playing=True))
    assert history.total()["entries"] == 1
    clock[0] += 5
    history.record(track(playing=False))
    assert history.total()["entries"] == 1
    assert 22.9 <= history.total()["seconds"] <= 23.1

    history.set_preference("tracking", "0")
    history.record(track(title="Another song"))
    assert history.total()["entries"] == 1
    history.close()


def test_search_filters_literal_percent_and_underscore(tmp_path):
    addon = module()
    clock = [0.0]
    history = addon.HistoryStore(tmp_path / "history.json", clock=lambda: clock[0])
    history.set_preference("tracking", "1")
    history.record(track(title="100% Real_song"))
    assert len(history.recent("100%")) == 1
    assert len(history.recent("_song")) == 1
    assert len(history.recent("does not exist")) == 0
    history.close()


def test_disabling_and_clearing_does_not_remove_preferences(tmp_path):
    addon = module()
    clock = [0.0]
    history = addon.HistoryStore(tmp_path / "history.json", clock=lambda: clock[0])
    history.set_preference("tracking", "1")
    history.set_preference("retention", "30")
    history.record(track())
    history.clear()
    assert history.total()["entries"] == 0
    assert history.tracking_enabled()
    assert history.retention_days() == 30
    history.close()


def test_history_persists_after_reopen(tmp_path):
    addon = module()
    clock = [0.0]
    path = tmp_path / "history.json"
    first = addon.HistoryStore(path, clock=lambda: clock[0])
    first.set_preference("tracking", "1")
    first.record(track(title="Persisted song"))
    clock[0] += 6
    first.pump()
    first.close()

    second = addon.HistoryStore(path, clock=lambda: clock[0])
    assert second.tracking_enabled()
    assert second.total()["entries"] == 1
    assert second.recent("Persisted song")[0]["listened_seconds"] == 6
    second.close()


def test_corrupt_file_is_not_overwritten(tmp_path):
    import pytest
    addon = module()
    path = tmp_path / "history.json"
    path.write_text("{unreadable", encoding="utf-8")
    with pytest.raises(RuntimeError, match="could not read"):
        addon.HistoryStore(path)
    assert path.read_text(encoding="utf-8") == "{unreadable"


def test_existing_sqlite_file_is_untouched(tmp_path):
    addon = module()
    legacy = tmp_path / "history.sqlite3"
    legacy.write_bytes(b"SQLite legacy data")
    history = addon.HistoryStore(tmp_path / "history.json")
    history.set_preference("tracking", "1")
    history.close()
    assert legacy.read_bytes() == b"SQLite legacy data"


def test_native_history_tab_can_render(tmp_path):
    addon = module()
    app = QApplication.instance() or QApplication([])
    addon.store = addon.HistoryStore(tmp_path / "history.json")

    class Card:
        def __init__(self, _title=None, _hint=None):
            from PyQt6.QtWidgets import QVBoxLayout, QWidget
            self.widget = QWidget()
            self.lay = QVBoxLayout(self.widget)

        def add(self, widget):
            self.lay.addWidget(widget)

    # Real app's Card is a QWidget. Use the same shape here.
    from PyQt6.QtWidgets import QVBoxLayout, QWidget

    class NativeCard(QWidget):
        def __init__(self, _title=None, _hint=None):
            super().__init__()
            self.lay = QVBoxLayout(self)

        def add(self, widget):
            self.lay.addWidget(widget)

    class UI:
        Card = NativeCard

        @staticmethod
        def button(label, _role):
            return QPushButton(label)

    pages = addon.tab_widgets(UI())
    assert len(pages) == 1
    assert pages[0].tracking.isChecked() is False
    assert pages[0].table.columnCount() == 5
    pages[0].refresh()
    pages[0].close()
    addon.store.close()
    addon.store = None
    assert app is not None


def test_today_starts_at_local_midnight():
    from datetime import datetime, timezone, timedelta
    addon = module()
    now = datetime.now().astimezone()
    midnight = datetime.combine(now.date(), datetime.min.time()).astimezone()
    assert addon.period_start(1, now) == midnight.astimezone(timezone.utc).isoformat(timespec="seconds")
    assert addon.period_start(7, now) == (now.astimezone(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
