"""FTL's read-only, loopback-only browser source. No external dependencies."""
import bisect
import json
import math
import os
import re
import socket
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
POLL_MS = 50
STALE_SECONDS = 1.5
MAX_HEADER = 8192
DEFAULT_PORT = 17854
COLOR = re.compile(r"#[0-9a-fA-F]{6}\Z")

api = None
service = None
timer = None


def number(value, default, low, high):
    try:
        n = float(value)
        if math.isfinite(n):
            return max(low, min(high, n))
    except (TypeError, ValueError, OverflowError):
        pass
    return default


def color(value, default):
    return value.upper() if isinstance(value, str) and COLOR.fullmatch(value) else default


def choice(value, options, default):
    return value if value in options else default


def parse_settings(raw):
    return {
        "port": int(number(raw.get("port"), DEFAULT_PORT, 1024, 65535)),
        "font": str(raw.get("font", "Segoe UI"))[:120].strip() or "Segoe UI",
        "font_size": int(number(raw.get("font_size"), 64, 16, 200)),
        "text_color": color(raw.get("text_color"), "#FFFFFF"),
        "highlight_color": color(raw.get("highlight_color"), "#8EE8FF"),
        "album_color": raw.get("album_color") is True,
        "karaoke": raw.get("karaoke", True) is True,
        "outline": raw.get("outline", True) is True,
        "next_line": raw.get("next_line", False) is True,
        "position": choice(raw.get("position"), ("top", "center", "bottom"), "bottom"),
        "alignment": choice(raw.get("alignment"), ("left", "center", "right"), "center"),
        "margin": int(number(raw.get("margin"), 24, 0, 300)),
        "offset_ms": int(number(raw.get("offset_ms"), 0, -10000, 10000)),
        "hide_paused": raw.get("hide_paused", True) is True,
        "hide_gaps": raw.get("hide_gaps", True) is True,
    }


def field(line, name, default=None):
    if isinstance(line, dict):
        return line.get(name, default)
    return getattr(line, name, default)


def word_progress(line, pos):
    """Use only the timing FTL already supplies; do not estimate missing words."""
    text = field(line, "text", "")
    chars = field(line, "chars")
    if not chars or len(chars) != len(text):
        return []
    parts = []
    try:
        for match in re.finditer(r"\s+|\S+", text):
            word = match.group()
            if word.isspace():
                parts.append({"text": word, "fill": 0})
                continue
            elapsed = []
            for start, end in chars[match.start():match.end()]:
                if not math.isfinite(start) or not math.isfinite(end) or end < start:
                    return []
                elapsed.append(1 if pos >= end else 0 if pos <= start else (pos-start)/(end-start))
            parts.append({"text": word, "fill": round(100 * sum(elapsed) / len(elapsed))})
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return []
    return parts


def blank(settings):
    # Do not expose track identifiers or full lyrics through the HTTP API.
    return {"text": "", "next": "", "words": [], "style": {k: v for k, v in settings.items()
            if k not in ("port", "offset_ms", "hide_gaps", "hide_paused")}}


def frame_for(lines, times, pos, playing, settings, accent=None):
    out = blank(settings)
    if settings["album_color"] and accent:
        out["style"]["highlight_color"] = color(accent, settings["highlight_color"])
    if not lines or (not playing and settings["hide_paused"]):
        return out
    pos += settings["offset_ms"] / 1000
    idx = bisect.bisect_right(times, pos) - 1
    if not 0 <= idx < len(lines):
        return out
    line = lines[idx]
    text = field(line, "text", "")
    if not text:
        return out
    next_time = times[idx+1] if idx+1 < len(times) else times[idx]+6
    end = field(line, "end")
    if end is None:
        end = min(next_time, times[idx] + max(2, len(text)*0.09))
    if settings["hide_gaps"] and pos > end + 3.5:
        return out
    out["text"] = text
    if settings["karaoke"]:
        out["words"] = word_progress(line, pos)
    if settings["next_line"] and idx+1 < len(lines):
        out["next"] = field(lines[idx+1], "text", "")
    return out


class CallbackPlayback:
    """Fallback for API v1 hosts without the optional read-only overlay adapter."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.track = None
        self.anchor = 0.0
        self.cache = {}

    def on_track(self, track):
        self.track = dict(track) if track else None
        self.anchor = self.clock()

    def on_lyrics(self, key, lines):
        valid = []
        for line in lines or []:
            if not isinstance(line, dict) or not isinstance(line.get("text"), str):
                continue
            try:
                t = float(line["time"])
            except (TypeError, ValueError, KeyError):
                continue
            if math.isfinite(t):
                end = line.get("end")
                if not isinstance(end, (int, float)) or not math.isfinite(end):
                    end = None
                valid.append({"time": t, "text": line["text"], "end": end})
        valid.sort(key=lambda line: line["time"])
        self.cache[str(key)] = valid
        while len(self.cache) > 8:
            del self.cache[next(iter(self.cache))]

    def snapshot(self, settings):
        if not self.track:
            return blank(settings)
        track = self.track
        playing = bool(track.get("playing"))
        pos = number(track.get("position"), 0, 0, 86400)
        if playing:
            pos += max(0, self.clock()-self.anchor)
        duration = number(track.get("duration"), 0, 0, 86400)
        if duration and pos >= duration:
            return blank(settings)
        lines = self.cache.get(str(track.get("key")), [])
        return frame_for(lines, [line["time"] for line in lines], pos, playing, settings)


class LoopbackSource:
    """Small read-only HTTP/1.1 endpoint using stdlib sockets (works in frozen builds
    without assuming http.server was bundled). Fixed routes, no disk serving or CORS.
    """
    def __init__(self, port, token, assets, clock=time.monotonic):
        self.port = port
        self.prefix = "/" + token + "/"
        self.assets = assets
        self.clock = clock
        self.closed = threading.Event()
        self.snapshot = (0, b"{}")
        self.empty = b"{}"
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # Avoid SO_REUSEADDR on Windows, where it can steal another listener.
            if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            elif os.name != "nt":
                self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.listener.bind((HOST, port))
            self.port = self.listener.getsockname()[1]
            self.listener.listen(12)
            self.listener.settimeout(0.25)
        except Exception:
            self.listener.close()
            raise
        self.thread = threading.Thread(target=self._serve, name="FTL-OBS", daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f"http://{HOST}:{self.port}{self.prefix}"

    def publish(self, frame):
        encode = lambda v: json.dumps(v, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        self.empty = encode(dict(frame, text="", next="", words=[]))
        self.snapshot = (self.clock(), encode(frame))

    def stop(self):
        self.closed.set()
        self.listener.close()
        self.thread.join(timeout=1)

    def _serve(self):
        while not self.closed.is_set():
            try:
                conn, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                try:
                    self._request(conn)
                except (OSError, UnicodeError, ValueError):
                    pass

    def _request(self, conn):
        deadline = self.clock() + 0.35
        header = b""
        while b"\r\n\r\n" not in header and len(header) < MAX_HEADER:
            remaining = deadline - self.clock()
            if remaining <= 0:
                return
            conn.settimeout(remaining)
            part = conn.recv(min(2048, MAX_HEADER-len(header)))
            if not part:
                return
            header += part
        if b"\r\n\r\n" not in header:
            return
        rows = header.split(b"\r\n\r\n", 1)[0].decode("iso-8859-1").split("\r\n")
        method, path, version = rows[0].split(" ")
        hosts = [row.split(":", 1)[1].strip() for row in rows[1:] if row.lower().startswith("host:")]
        conn.settimeout(0.35)
        if hosts != [f"{HOST}:{self.port}"] or version not in ("HTTP/1.0", "HTTP/1.1"):
            return self._reply(conn, "400 Bad Request", "text/plain", b"Bad request")
        if method not in ("GET", "HEAD"):
            return self._reply(conn, "405 Method Not Allowed", "text/plain", b"Method not allowed")
        path = path.split("?", 1)[0]
        if path == self.prefix + "state":
            at, data = self.snapshot
            if self.clock()-at > STALE_SECONDS:
                data = self.empty
            return self._reply(conn, "200 OK", "application/json; charset=utf-8", data, method)
        if path.startswith(self.prefix):
            item = self.assets.get(path[len(self.prefix):])
            if item:
                return self._reply(conn, "200 OK", *item, method)
        return self._reply(conn, "404 Not Found", "text/plain", b"Not found", method)

    @staticmethod
    def _reply(conn, status, content_type, body, method="GET"):
        header = (
            f"HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {len(body)}\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\nX-Content-Type-Options: nosniff\r\n"
            "Referrer-Policy: no-referrer\r\nX-Frame-Options: DENY\r\n"
            "Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'\r\n\r\n"
        ).encode("ascii")
        conn.sendall(header + (body if method != "HEAD" else b""))


def get_token(folder):
    path = Path(folder) / "browser-token.txt"
    try:
        token = path.read_text(encoding="ascii").strip()
        if re.fullmatch(r"[a-f0-9]{48}", token):
            return token
    except (OSError, UnicodeError):
        pass
    token = os.urandom(24).hex()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(token, encoding="ascii")
    os.replace(tmp, path)
    return token


def find_overlay():
    # Verified against upstream 2.2.0. This adapter does not patch FTL.
    from PyQt6.QtWidgets import QApplication
    for widget in QApplication.topLevelWidgets():
        cls = type(widget)
        if cls.__name__ == "Overlay" and cls.__module__ == "followthelyrics.overlay.window":
            return widget
    return None


def overlay_frame(overlay, settings):
    if overlay.track is None or overlay.state != "ok":
        return blank(settings)
    pos = overlay.position()
    duration = getattr(overlay.track, "duration", 0)
    if duration and overlay.raw_position() >= duration:
        return blank(settings)
    accent = None
    if settings["album_color"]:
        colors = overlay.colors()
        if colors:
            accent = colors[0].name()
    return frame_for(overlay.lines, overlay.times, pos, overlay.playing, settings, accent)


class Integration:
    def __init__(self, app_api):
        self.api = app_api
        self.settings = parse_settings(app_api.get_settings())
        self.fallback = CallbackPlayback()
        self.overlay = None
        self.mode = "Waiting for FTL"
        self.server = None
        self.error = ""
        self.last_lookup = 0
        self.token = get_token(app_api.data_dir)
        self.assets = {
            "": ("text/html; charset=utf-8", (ROOT / "overlay.html").read_bytes()),
            "overlay.css": ("text/css; charset=utf-8", (ROOT / "overlay.css").read_bytes()),
            "overlay.js": ("application/javascript; charset=utf-8", (ROOT / "overlay.js").read_bytes()),
        }
        self.start()

    def start(self):
        self.stop()
        try:
            self.server = LoopbackSource(self.settings["port"], self.token, self.assets)
            self.server.publish(blank(self.settings))
            self.error = ""
            # Never log the secret source URL.
            self.api.log(f"OBS browser source listening on {HOST}:{self.server.port}")
        except OSError as exc:
            self.server = None
            self.error = f"Cannot listen on port {self.settings['port']}: {exc}. Choose another port in General → OBS Integration."
            self.api.log(self.error)

    def stop(self):
        if self.server:
            self.server.stop()
            self.server = None

    def configure(self, raw):
        old_port = self.settings["port"]
        self.settings = parse_settings(raw)
        if old_port != self.settings["port"]:
            self.start()
        self.tick()

    def tick(self):
        if not self.server:
            return
        now = time.monotonic()
        if self.overlay is None and now-self.last_lookup >= 1:
            self.last_lookup = now
            self.overlay = find_overlay()
        try:
            if self.overlay is not None:
                frame = overlay_frame(self.overlay, self.settings)
                self.mode = "FTL playback clock"
            else:
                frame = self.fallback.snapshot(self.settings)
                self.mode = "API fallback (line timing)"
            self.server.publish(frame)
        except (AttributeError, RuntimeError, TypeError, ValueError, IndexError):
            # Private adapter can change between FTL releases. Fail closed and
            # retain the documented event-based fallback.
            self.overlay = None
            self.mode = "API fallback (line timing)"
            self.server.publish(self.fallback.snapshot(self.settings))


def on_enable(app_api):
    global api, service, timer
    from PyQt6.QtCore import QTimer
    api = app_api
    service = Integration(app_api)
    timer = QTimer()
    timer.setInterval(POLL_MS)
    timer.timeout.connect(service.tick)
    timer.start()


def on_disable():
    global api, service, timer
    if timer is not None:
        timer.stop()
        timer.deleteLater()
        timer = None
    if service is not None:
        service.stop()
        service = None
    api = None


def on_track(track):
    if service is not None:
        service.fallback.on_track(track)


def on_lyrics(key, lines):
    if service is not None:
        service.fallback.on_lyrics(key, lines)


def on_settings_changed(settings):
    if service is not None:
        service.configure(settings)


def tab_widgets(ui):
    from PyQt6.QtCore import QTimer, QUrl
    from PyQt6.QtGui import QDesktopServices
    from PyQt6.QtWidgets import (QApplication, QWidget, QLabel, QLineEdit,
                                 QVBoxLayout, QHBoxLayout, QPushButton)
    root = QWidget()
    layout = QVBoxLayout(root)
    layout.setContentsMargins(0, 0, 0, 0)
    title = QLabel("OBS Browser Source")
    title.setStyleSheet("font-size: 19px; font-weight: bold;")
    layout.addWidget(title)
    status = QLabel()
    status.setWordWrap(True)
    layout.addWidget(status)
    url = QLineEdit()
    url.setReadOnly(True)
    layout.addWidget(url)
    buttons = QHBoxLayout()
    copy = QPushButton("Copy URL")
    preview = QPushButton("Open preview")
    retry = QPushButton("Retry server")
    for button in (copy, preview, retry):
        buttons.addWidget(button)
    layout.addLayout(buttons)
    copy.clicked.connect(lambda: QApplication.clipboard().setText(url.text()))
    preview.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url.text())))
    retry.clicked.connect(lambda: service.start() if service and not service.server else None)
    hide = QPushButton("Hide desktop lyrics")
    layout.addWidget(hide)
    guide = QLabel(
        "1. In OBS, add a Browser source (not Local file).\n"
        "2. Paste the URL above. Set the size to your canvas, e.g. 1920 × 1080.\n"
        "3. Leave the source background transparent and keep its URL private.\n"
        "4. Hide FTL desktop lyrics using the button above or the FTL tray menu.\n\n"
        "Change appearance, timing and port in General → OBS Integration. "
        "No text is displayed until FTL has lyrics and playback is active."
    )
    guide.setWordWrap(True)
    layout.addWidget(guide)
    layout.addStretch()

    def controller():
        if not service or service.overlay is None:
            return None
        for widget in QApplication.topLevelWidgets():
            obj = getattr(widget, "app", None)
            if getattr(obj, "overlay", None) is service.overlay and callable(getattr(obj, "set_visible", None)):
                return obj
        return None

    def toggle_desktop():
        app = controller()
        if app:
            app.set_visible(bool(app.overlay.user_hidden))
            refresh()

    def refresh():
        running = bool(service and service.server)
        target = service.server.url if running else ""
        if url.text() != target:
            url.setText(target)
        copy.setEnabled(running)
        preview.setEnabled(running)
        retry.setEnabled(bool(service and not running))
        status.setText(f"Ready · {service.mode}" if running else
                       (service.error if service else "Addon disabled"))
        app = controller()
        hide.setEnabled(app is not None)
        hide.setText("Show desktop lyrics" if app and app.overlay.user_hidden else "Hide desktop lyrics")

    hide.clicked.connect(toggle_desktop)
    refresh_timer = QTimer(root)
    refresh_timer.setInterval(500)
    refresh_timer.timeout.connect(refresh)
    refresh_timer.start()
    refresh()
    return [root]
