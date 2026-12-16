"""Local listening history for FollowTheLyrics."""

import json
import os
import tempfile
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

api = None
store = None
heartbeat = None
windows = []
QUALIFY_SECONDS = 15.0
HEARTBEAT_MS = 2000
MAX_TICK_SECONDS = 8.0


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def period_start(days, now=None):
    """Today begins at local midnight; other periods are rolling windows."""
    now = (now or datetime.now().astimezone()).astimezone()
    if days == 1:
        # Use local timezone rules for midnight, including DST changes.
        midnight = datetime.combine(now.date(), datetime.min.time()).astimezone()
        start = midnight.astimezone(timezone.utc)
    else:
        start = now.astimezone(timezone.utc) - timedelta(days=days)
    return start.isoformat(timespec="seconds")


def duration_text(value):
    seconds = max(0, int(value or 0))
    hours, seconds = divmod(seconds, 3600)
    minutes, _ = divmod(seconds, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m"
    return f"{max(0, int(value or 0))}s"


class HistoryStore:
    """Atomic JSON storage, compatible with frozen builds without sqlite3."""

    def __init__(self, path, clock=None):
        self.path = Path(path)
        self.clock = clock or time.monotonic
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.sessions = []
        self.preferences = {}
        self.next_id = 1
        self.current_id = None
        self.current_identity = None
        self.playing = False
        self.last_tick = self.clock()
        self.last_prune = self.clock()
        self.last_save = self.clock()
        self.dirty = False
        self._load()
        self.prune()

    def _load(self):
        if not self.path.is_file():
            return
        try:
            with self.path.open("r", encoding="utf-8") as file:
                data = json.load(file)
            if not isinstance(data, dict) or data.get("version") != 1:
                raise ValueError("Unsupported Music History file format")
            records = data.get("sessions", [])
            prefs = data.get("preferences", {})
            if not isinstance(records, list) or not isinstance(prefs, dict):
                raise ValueError("Invalid Music History data")
            self.sessions = [
                record for record in records
                if isinstance(record, dict)
                and isinstance(record.get("id"), int)
                and isinstance(record.get("title"), str)
                and isinstance(record.get("artist"), str)
                and isinstance(record.get("started_at"), str)
                and isinstance(record.get("listened_seconds"), (int, float))
                and not isinstance(record.get("listened_seconds"), bool)
                and record.get("listened_seconds") >= 0
            ]
            self.preferences = {
                k: str(v) for k, v in prefs.items() if isinstance(k, str)
            }
            self.next_id = max(
                [record["id"] for record in self.sessions], default=0
            ) + 1
        except (OSError, ValueError, TypeError) as error:
            # Do not silently overwrite an unreadable history file.
            raise RuntimeError(
                "Music History could not read its data file: "
                + str(self.path)
            ) from error

    def _save(self):
        if not self.dirty:
            return
        data = {
            "version": 1,
            "preferences": self.preferences,
            "sessions": self.sessions,
        }
        descriptor, name = tempfile.mkstemp(
            prefix=".history-", suffix=".tmp", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, separators=(",", ":"))
                file.flush()
                os.fsync(file.fileno())
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)
        self.dirty = False
        self.last_save = self.clock()

    def preference(self, key, default):
        return self.preferences.get(key, default)

    def tracking_enabled(self):
        return self.preference("tracking", "0") == "1"

    def retention_days(self):
        try:
            days = int(self.preference("retention", "365"))
        except (ValueError, TypeError):
            return 365
        return days if days in (0, 30, 90, 365) else 365

    def set_preference(self, key, value):
        self.pump()
        value = str(value)
        if self.preferences.get(key) != value:
            self.preferences[key] = value
            self.dirty = True
        if key == "tracking" and value != "1":
            self.stop()
        if key == "retention":
            self.prune()
        self._save()

    def stop(self):
        self.pump()
        self.current_id = None
        self.current_identity = None
        self.playing = False
        self.last_tick = self.clock()
        self._save()

    def record(self, track):
        self.pump()
        if not self.tracking_enabled():
            self.stop()
            return
        if not isinstance(track, dict) or not track.get("title"):
            self.stop()
            return
        title = str(track.get("title") or "").strip()[:300]
        artist = str(track.get("artist") or "").strip()[:300]
        album = str(track.get("album") or "").strip()[:300]
        source = str(track.get("app") or "").strip()[:200]
        identity = (title.casefold(), artist.casefold(), source.casefold())
        playing = bool(track.get("playing"))
        if self.current_identity != identity:
            self.current_id = None
            self.current_identity = identity
        if playing and self.current_id is None:
            now = utc_now()
            record = {
                "id": self.next_id,
                "title": title,
                "artist": artist,
                "album": album,
                "source": source,
                "started_at": now,
                "last_seen": now,
                "listened_seconds": 0.0,
            }
            self.sessions.append(record)
            self.current_id = self.next_id
            self.next_id += 1
            self.dirty = True
            self._save()
        self.playing = playing
        self.last_tick = self.clock()

    def pump(self):
        now = self.clock()
        delta = max(0.0, now - self.last_tick)
        self.last_tick = now
        if (
            self.playing and self.current_id is not None
            and self.tracking_enabled()
        ):
            delta = min(MAX_TICK_SECONDS, delta)
            if delta > 0:
                for record in reversed(self.sessions):
                    if record["id"] == self.current_id:
                        record["listened_seconds"] += delta
                        record["last_seen"] = utc_now()
                        self.dirty = True
                        break
        if now - self.last_prune >= 3600:
            self.prune()
        if now - self.last_save >= 10:
            self._save()

    def prune(self, force=False):
        days = self.retention_days()
        if days:
            cutoff = (
                datetime.now(timezone.utc) - timedelta(days=days)
            ).isoformat(timespec="seconds")
            kept = [
                record for record in self.sessions
                if record["started_at"] >= cutoff
                or record["id"] == self.current_id
            ]
            if len(kept) != len(self.sessions):
                self.sessions = kept
                self.dirty = True
        self.last_prune = self.clock()
        self._save()

    def clear(self):
        self.stop()
        self.sessions.clear()
        self.dirty = True
        self._save()

    def total(self):
        return {
            "entries": len(self.sessions),
            "artists": len({
                row["artist"] for row in self.sessions
            }),
            "seconds": sum(
                row["listened_seconds"] for row in self.sessions
            ),
            "plays": sum(
                row["listened_seconds"] >= QUALIFY_SECONDS
                for row in self.sessions
            ),
        }

    def recent(self, query="", minimum="", limit=250):
        needle = query.strip()[:120].casefold()
        records = (
            row for row in self.sessions
            if (not minimum or row["started_at"] >= minimum)
            and (
                not needle or needle in row["title"].casefold()
                or needle in row["artist"].casefold()
            )
        )
        return sorted(
            records,
            key=lambda row: (row["started_at"], row["id"]),
            reverse=True,
        )[:min(1000, max(1, int(limit)))]

    def top_songs(self, limit=8):
        grouped = {}
        for record in self.sessions:
            if record["listened_seconds"] < QUALIFY_SECONDS:
                continue
            key = (record["title"].casefold(), record["artist"].casefold())
            if key not in grouped:
                grouped[key] = {
                    "title": record["title"], "artist": record["artist"],
                    "plays": 0, "seconds": 0.0,
                }
            grouped[key]["plays"] += 1
            grouped[key]["seconds"] += record["listened_seconds"]
        return sorted(
            grouped.values(),
            key=lambda row: (-row["plays"], -row["seconds"]),
        )[:limit]

    def top_artists(self, limit=8):
        grouped = {}
        for record in self.sessions:
            if record["listened_seconds"] < QUALIFY_SECONDS:
                continue
            key = record["artist"].casefold()
            if key not in grouped:
                grouped[key] = {
                    "artist": record["artist"], "plays": 0, "seconds": 0.0,
                }
            grouped[key]["plays"] += 1
            grouped[key]["seconds"] += record["listened_seconds"]
        return sorted(
            grouped.values(),
            key=lambda row: (-row["plays"], -row["seconds"]),
        )[:limit]

    def close(self):
        self.stop()


def notify():
    for view in list(windows):
        try:
            view.refresh()
        except RuntimeError:
            windows.remove(view)


def on_enable(app_api):
    global api, store, heartbeat
    api = app_api
    api.data_dir.mkdir(parents=True, exist_ok=True)
    store = HistoryStore(api.data_dir / "history.json")
    heartbeat = QTimer()
    heartbeat.setInterval(HEARTBEAT_MS)
    heartbeat.timeout.connect(store.pump)
    heartbeat.start()


def on_track(track):
    if store is not None:
        store.record(track)


def on_disable():
    global api, store, heartbeat
    if heartbeat is not None:
        heartbeat.stop()
        heartbeat = None
    if store is not None:
        store.close()
        store = None
    windows.clear()
    api = None


def make_cell(value):
    cell = QTableWidgetItem(str(value))
    cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    return cell


def make_table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setMinimumHeight(190)
    table.horizontalHeader().setStretchLastSection(True)
    return table


def fill_table(table, data):
    table.setUpdatesEnabled(False)
    table.setRowCount(len(data))
    for row_index, row in enumerate(data):
        for col_index, value in enumerate(row):
            table.setItem(row_index, col_index, make_cell(value))
    table.setUpdatesEnabled(True)


class HistoryPage(QWidget):
    def __init__(self, ui):
        super().__init__()
        self.ui = ui
        self.refreshing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        overview = ui.Card("Listening overview", "Only music played while recording is enabled.")
        stats = QHBoxLayout()
        stats.setSpacing(18)
        self.figures = {}
        for label in ("Recorded sessions", "Qualified plays", "Artists", "Listening time"):
            column = QVBoxLayout()
            value = QLabel("0")
            value.setProperty("role", "nptitle")
            title = QLabel(label)
            title.setProperty("role", "hint")
            column.addWidget(value)
            column.addWidget(title)
            stats.addLayout(column, 1)
            self.figures[label] = value
        overview.lay.addLayout(stats)
        layout.addWidget(overview)

        history = ui.Card("Recently played", "Search tracks and filter by date.")
        filters = QHBoxLayout()
        filters.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by song or artist…")
        self.search.textChanged.connect(self.refresh)
        self.period = QComboBox()
        for label, days in (
            ("All time", 0), ("Today", 1), ("Last 7 days", 7), ("Last 30 days", 30)
        ):
            self.period.addItem(label, days)
        self.period.currentIndexChanged.connect(self.refresh)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.period)
        history.lay.addLayout(filters)
        self.table = make_table(["Played", "Song", "Artist", "Source", "Listening"])
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        history.add(self.table)
        self.summary = QLabel("")
        self.summary.setProperty("role", "hint")
        history.add(self.summary)
        layout.addWidget(history)

        leaders = QHBoxLayout()
        leaders.setSpacing(14)
        tracks = ui.Card("Top songs", "Sessions with at least 15 seconds of playback.")
        artists = ui.Card("Top artists", "Ranked by qualified plays.")
        self.songs = make_table(["Song", "Artist", "Plays"])
        self.artists = make_table(["Artist", "Plays"])
        self.songs.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.artists.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        tracks.add(self.songs)
        artists.add(self.artists)
        leaders.addWidget(tracks, 1)
        leaders.addWidget(artists, 1)
        layout.addLayout(leaders)

        settings_card = ui.Card(
            "History settings", "Your history stays on this computer."
        )
        self.tracking = QCheckBox("Record listening history")
        self.tracking.setChecked(store.tracking_enabled() if store else False)
        self.tracking.toggled.connect(self.set_tracking)
        settings_card.add(self.tracking)

        retention = QHBoxLayout()
        retention.addWidget(QLabel("Keep history for"))
        self.retention = QComboBox()
        for label, days in (
            ("30 days", 30), ("90 days", 90),
            ("1 year", 365), ("Forever", 0)
        ):
            self.retention.addItem(label, days)
        selected = self.retention.findData(store.retention_days() if store else 365)
        self.retention.setCurrentIndex(max(0, selected))
        self.retention.currentIndexChanged.connect(self.set_retention)
        retention.addWidget(self.retention)
        retention.addStretch(1)
        settings_card.lay.addLayout(retention)

        controls = QHBoxLayout()
        self.status = QLabel("Recording is off")
        self.status.setProperty("role", "hint")
        controls.addWidget(self.status, 1)
        clear = ui.button("Clear history", "ghost")
        clear.clicked.connect(self.clear_history)
        controls.addWidget(clear)
        settings_card.lay.addLayout(controls)
        layout.addWidget(settings_card)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh)
        self.refresh_timer.start(5000)
        self.destroyed.connect(lambda: None)
        windows.append(self)
        self.refresh()

    def set_tracking(self, enabled):
        if store is not None:
            store.set_preference("tracking", "1" if enabled else "0")
        self.refresh()

    def set_retention(self):
        if store is not None:
            store.set_preference("retention", self.retention.currentData())
        self.refresh()

    def clear_history(self):
        if store is None:
            return
        answer = QMessageBox.question(
            self, "Clear listening history",
            "Delete all recorded listening history? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            store.clear()
            self.refresh()

    def refresh(self):
        if store is None or self.refreshing:
            return
        self.refreshing = True
        try:
            values = store.total()
            self.figures["Recorded sessions"].setText(str(values["entries"]))
            self.figures["Qualified plays"].setText(str(values["plays"] or 0))
            self.figures["Artists"].setText(str(values["artists"]))
            self.figures["Listening time"].setText(duration_text(values["seconds"]))
            self.status.setText(
                "Recording is enabled" if store.tracking_enabled()
                else "Recording is off"
            )
            days = self.period.currentData() or 0
            minimum = ""
            if days:
                minimum = period_start(days)
            rows = store.recent(self.search.text(), minimum)
            def display_time(timestamp):
                try:
                    return datetime.fromisoformat(timestamp).astimezone().strftime(
                        "%d %b %Y, %H:%M"
                    )
                except ValueError:
                    return timestamp

            fill_table(self.table, [
                (display_time(row["started_at"]), row["title"],
                 row["artist"] or "Unknown artist", row.get("source") or "Unknown",
                 duration_text(row["listened_seconds"]))
                for row in rows
            ])
            self.summary.setText(
                f"Showing {len(rows)} most recent matching sessions."
                if rows else "No listening history for these filters."
            )
            fill_table(self.songs, [
                (row["title"], row["artist"], row["plays"])
                for row in store.top_songs()
            ])
            fill_table(self.artists, [
                (row["artist"] or "Unknown", row["plays"])
                for row in store.top_artists()
            ])
        finally:
            self.refreshing = False

    def closeEvent(self, event):
        if self in windows:
            windows.remove(self)
        self.refresh_timer.stop()
        super().closeEvent(event)


def tab_widgets(ui):
    if store is None:
        return []
    return [HistoryPage(ui)]
