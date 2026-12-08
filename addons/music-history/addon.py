"""Local listening history for FollowTheLyrics."""

import sqlite3
import time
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
    def __init__(self, path, clock=None):
        self.clock = clock or time.monotonic
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                artist TEXT NOT NULL,
                album TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT '',
                started_at TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                listened_seconds REAL NOT NULL DEFAULT 0
            )
        """)
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS preferences (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS history_recent "
            "ON sessions(started_at DESC)"
        )
        self.db.commit()
        self.current_id = None
        self.current_identity = None
        self.playing = False
        self.last_tick = self.clock()
        self.last_prune = 0.0
        self.prune()

    def preference(self, key, default):
        row = self.db.execute(
            "SELECT value FROM preferences WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default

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
        self.db.execute(
            "INSERT INTO preferences(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )
        self.db.commit()
        if key == "tracking" and str(value) != "1":
            self.stop()
        if key == "retention":
            self.prune(force=True)

    def stop(self):
        self.pump()
        self.current_id = None
        self.current_identity = None
        self.playing = False
        self.last_tick = self.clock()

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
            cursor = self.db.execute(
                "INSERT INTO sessions "
                "(title, artist, album, source, started_at, last_seen) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (title, artist, album, source, now, now),
            )
            self.current_id = cursor.lastrowid
            self.db.commit()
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
                self.db.execute(
                    "UPDATE sessions "
                    "SET listened_seconds = listened_seconds + ?, "
                    "last_seen = ? WHERE id = ?",
                    (delta, utc_now(), self.current_id),
                )
                self.db.commit()
        if now - self.last_prune >= 3600:
            self.prune()

    def prune(self, force=False):
        days = self.retention_days()
        if days:
            cutoff = (
                datetime.now(timezone.utc) - timedelta(days=days)
            ).isoformat(timespec="seconds")
            self.db.execute(
                "DELETE FROM sessions WHERE started_at < ? "
                "AND id != COALESCE(?, -1)",
                (cutoff, self.current_id),
            )
            self.db.commit()
        self.last_prune = self.clock()

    def clear(self):
        self.stop()
        self.db.execute("DELETE FROM sessions")
        self.db.commit()

    def total(self):
        row = self.db.execute(
            "SELECT COUNT(*) AS entries, "
            "COUNT(DISTINCT artist) AS artists, "
            "COALESCE(SUM(listened_seconds), 0) AS seconds, "
            "SUM(CASE WHEN listened_seconds >= ? THEN 1 ELSE 0 END) "
            "AS plays FROM sessions",
            (QUALIFY_SECONDS,),
        ).fetchone()
        return dict(row)

    def recent(self, query="", minimum="", limit=250):
        sql = (
            "SELECT title, artist, source, started_at, listened_seconds "
            "FROM sessions WHERE 1=1"
        )
        params = []
        if minimum:
            sql += " AND started_at >= ?"
            params.append(minimum)
        if query.strip():
            # Escape LIKE wildcards in user searches.
            term = query.strip()[:120]
            term = term.replace("\\", "\\\\").replace("%", "\\%")
            term = term.replace("_", "\\_")
            sql += (
                " AND (title LIKE ? ESCAPE '\\' "
                "OR artist LIKE ? ESCAPE '\\')"
            )
            params.extend((f"%{term}%", f"%{term}%"))
        sql += " ORDER BY started_at DESC, id DESC LIMIT ?"
        params.append(min(1000, max(1, int(limit))))
        return list(self.db.execute(sql, params))

    def top_songs(self, limit=8):
        return list(self.db.execute(
            "SELECT title, artist, COUNT(*) AS plays, "
            "SUM(listened_seconds) AS seconds FROM sessions "
            "WHERE listened_seconds >= ? "
            "GROUP BY title COLLATE NOCASE, artist COLLATE NOCASE "
            "ORDER BY plays DESC, seconds DESC LIMIT ?",
            (QUALIFY_SECONDS, limit),
        ))

    def top_artists(self, limit=8):
        return list(self.db.execute(
            "SELECT artist, COUNT(*) AS plays, "
            "SUM(listened_seconds) AS seconds FROM sessions "
            "WHERE listened_seconds >= ? "
            "GROUP BY artist COLLATE NOCASE "
            "ORDER BY plays DESC, seconds DESC LIMIT ?",
            (QUALIFY_SECONDS, limit),
        ))

    def close(self):
        self.stop()
        self.db.close()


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
    store = HistoryStore(api.data_dir / "history.sqlite3")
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
                minimum = (
                    datetime.now(timezone.utc) - timedelta(days=days)
                ).isoformat(timespec="seconds")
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
                 row["artist"] or "Unknown artist", row["source"] or "Unknown",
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
