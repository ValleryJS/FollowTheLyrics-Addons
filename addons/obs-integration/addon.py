"""FTL's read-only, loopback-only browser source. No external dependencies."""
import bisect
import copy
import json
import math
import os
import re
import socket
import struct
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
POLL_MS = 16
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
        "follow_display": raw.get("follow_display", True) is True,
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


# Native OBS options live in the add-on's own data folder, not FTL's config.json.
DISPLAY_DEFAULTS = {
    "mode": "edit", "position": "left", "style": "kinetic",
    "font": "Segoe UI Variable Display", "scale": 1.0, "color": "album",
    "tilt": True, "stack": True, "particles": True, "beat": True,
    "edit_model": "original", "edit_side": "right", "block_album": False,
    "block_scale": 1.0, "paper_scale": 1.0,
    "translation": False, "card": True, "title_drop": "always",
    "resolution": "1920x1080", "fps": 60, "offset_ms": 0,
}
EDIT_TEMPLATES = {"original": "Original", "block": "Block", "paper": "Paper cutout"}
MODEL_SCALES = {"block": "block_scale", "paper": "paper_scale"}
RESOLUTIONS = {"1280x720": (1280, 720), "1920x1080": (1920, 1080),
               "2560x1440": (2560, 1440), "1080x1920": (1080, 1920)}


def parse_display(raw):
    values = dict(DISPLAY_DEFAULTS)
    for key, allowed in {
        "mode": ("classic", "typewriter", "edit", "legacy"),
        "position": ("left", "center", "right"),
        "edit_model": tuple(EDIT_TEMPLATES),
        "edit_side": ("left", "center", "right"),
        "style": ("kinetic", "karaoke", "simple"),
        "color": ("album", "white"),
        "title_drop": ("always", "desktop", "never"),
        "resolution": tuple(RESOLUTIONS),
    }.items():
        values[key] = choice(raw.get(key), allowed, values[key])
    if values["title_drop"] == "desktop":
        values["title_drop"] = "always"
    for key in ("tilt", "stack", "particles", "beat", "translation", "card", "block_album"):
        values[key] = raw.get(key, values[key]) is True
    values["font"] = str(raw.get("font", values["font"]))[:120].strip() or values["font"]
    values["scale"] = number(raw.get("scale"), 1.0, .7, 1.6)
    for key in MODEL_SCALES.values():
        values[key] = number(raw.get(key, values["scale"]), values["scale"], .3, 1.6)
    values["fps"] = int(choice(raw.get("fps"), (30, 60), 60))
    values["offset_ms"] = int(number(raw.get("offset_ms"), 0, -10000, 10000))
    return values


def supports_edit_templates(overlay):
    """FTL 2.3 added native model planning and painting; older hosts lack both."""
    return all(callable(getattr(overlay, name, None))
               for name in ("edit_model", "draw_model"))


def effective_edit_model(display, overlay):
    return display["edit_model"] if supports_edit_templates(overlay) else "original"


def display_size_key(display, overlay):
    if display["mode"] == "edit":
        return MODEL_SCALES.get(effective_edit_model(display, overlay), "scale")
    return "scale"


def desktop_appearance(cfg):
    values = {k: cfg[k] for k in DISPLAY_DEFAULTS
              if k in cfg and k not in ("resolution", "fps", "offset_ms")}
    # Older hosts had a single size setting, so copy it into both model sizes.
    if "scale" in cfg:
        for key in MODEL_SCALES.values():
            values.setdefault(key, cfg["scale"])
    return values


def load_display(folder, legacy):
    path = Path(folder) / "obs-display.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return parse_display(data), False
    except (OSError, ValueError):
        pass
    return parse_display({"mode": "edit" if legacy["follow_display"] else "legacy",
                          "offset_ms": legacy["offset_ms"]}), True


def save_display(folder, values):
    path = Path(folder) / "obs-display.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(values, indent=2), encoding="utf-8")
    os.replace(tmp, path)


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
    """Bounded concurrent HTTP source. Clients wait for a new frame rather than
    repeatedly fetching the same PNG; slow clients never block Qt or each other.
    """
    JSON = "application/json; charset=utf-8"

    def __init__(self, port, token, assets, clock=time.monotonic):
        self.port = port
        self.prefix = "/" + token + "/"
        self.assets = assets
        self.clock = clock
        self.closed = threading.Event()
        self.condition = threading.Condition()
        self.snapshot = (0, b"{}")
        self.empty = b"{}"
        self.native_enabled = False
        self.last_client = -float("inf")
        self.sequence = 0
        self.packet = (0, self.JSON, self.empty, ())
        # Cached full-canvas compatibility PNG for older browser JS. Modern
        # clients opt in to a separate, explicitly positioned crop protocol.
        self.full_lock = threading.Lock()
        self.full_cache = None
        self.slots = threading.BoundedSemaphore(10)
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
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

    def _packet(self, at, kind, body, geometry=(), force=False):
        # Caller holds condition. Static/blank frames serve as a heartbeat,
        # without sending identical image data or advancing the sequence.
        if force or self.packet[1:] != (kind, body, geometry):
            self.sequence = (self.sequence + 1) & 0xffffffff
            self.condition.notify_all()
        self.packet = (at, kind, body, geometry)

    def publish(self, frame):
        encode = lambda v: json.dumps(v, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        empty = encode(dict(frame, text="", next="", words=[]))
        data = encode(frame)
        with self.condition:
            self.empty = empty
            self.snapshot = (self.clock(), data)
            if not self.native_enabled:
                self._packet(self.snapshot[0], self.JSON, data)

    def set_native(self, enabled):
        with self.condition:
            if self.native_enabled != enabled:
                self.native_enabled = enabled
                self._packet(self.clock(), self.JSON,
                             self.empty if enabled else self.snapshot[1], force=True)

    def clear_native(self):
        with self.condition:
            if self.native_enabled:
                self._packet(self.clock(), self.JSON, self.empty, force=True)

    def publish_native(self, data, geometry, captured_at):
        with self.condition:
            if self.native_enabled and not self.closed.is_set():
                self._packet(captured_at, "image/png" if data else self.JSON,
                             data if data else self.empty, geometry if data else ())

    def stop(self):
        self.closed.set()
        with self.condition:
            self.condition.notify_all()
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
            if not self.slots.acquire(blocking=False):
                conn.close()
                continue
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn):
        try:
            with conn:
                self._request(conn)
        except (OSError, UnicodeError, ValueError):
            pass
        finally:
            self.slots.release()

    def _request(self, conn):
        deadline = time.monotonic() + 0.35
        header = b""
        while b"\r\n\r\n" not in header and len(header) < MAX_HEADER:
            remaining = deadline - time.monotonic()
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
        conn.settimeout(0.5)
        if hosts != [f"{HOST}:{self.port}"] or version not in ("HTTP/1.0", "HTTP/1.1"):
            return self._reply(conn, "400 Bad Request", "text/plain", b"Bad request")
        if method not in ("GET", "HEAD"):
            return self._reply(conn, "405 Method Not Allowed", "text/plain", b"Method not allowed")
        path, _, query = path.partition("?")
        if path in (self.prefix + "frame", self.prefix + "frame-v2"):
            after = re.fullmatch(r"after=(\d{1,20})", query)
            return self._frame(conn, method, int(after[1]) if after else -1,
                               positioned=path.endswith("/frame-v2"))
        if path == self.prefix + "state":
            at, data = self.snapshot
            if self.clock()-at > STALE_SECONDS:
                data = self.empty
            return self._reply(conn, "200 OK", self.JSON, data, method)
        if path.startswith(self.prefix):
            item = self.assets.get(path[len(self.prefix):])
            if item:
                return self._reply(conn, "200 OK", *item, method)
        return self._reply(conn, "404 Not Found", "text/plain", b"Not found", method)

    def _frame(self, conn, method, after, positioned=False):
        deadline = time.monotonic() + .30
        with self.condition:
            self.last_client = self.clock()
            while not self.closed.is_set():
                if self.clock()-self.packet[0] > STALE_SECONDS:
                    self._packet(self.clock(), self.JSON, self.empty)
                if self.sequence != after or method == "HEAD":
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.condition.wait(remaining)
            at, kind, data, geometry = self.packet
            sequence = self.sequence
        if self.closed.is_set():
            return
        if sequence == after and method == "GET":
            return self._reply(conn, "204 No Content", self.JSON, b"", method)
        # The positioned protocol deliberately has no custom HTTP metadata.
        headers = "" if positioned else f"X-FTL-Sequence: {sequence}\r\n"
        if kind == "image/png" and geometry:
            width, height, x, y = geometry
            if positioned:
                # The crop is NEVER exposed as a bare image. Canvas dimensions,
                # absolute placement and sequence are in the same binary body,
                # even if OBS/CEF strips non-standard response headers.
                data = struct.pack(">4sIIIII", b"FTL2", sequence & 0xffffffff,
                                   width, height, x, y) + data
                kind = "application/octet-stream"
            else:
                # Old and cached clients may scale a bare PNG to fit. Give them
                # a true full-size transparent image, not the optimized crop.
                try:
                    data = self._full_canvas_png(sequence, data, geometry)
                    headers += f"X-FTL-Canvas: {width},{height}\r\nX-FTL-Offset: 0,0\r\n"
                except (ImportError, RuntimeError, ValueError):
                    kind, data = self.JSON, self.empty
        if positioned and kind == self.JSON:
            # JSON fallback also includes its sequence in the body.
            value = json.loads(data)
            value["sequence"] = str(sequence)
            data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return self._reply(conn, "200 OK", kind, data, method, headers)

    def _full_canvas_png(self, sequence, data, geometry):
        width, height, x, y = geometry
        with self.full_lock:
            if self.full_cache and self.full_cache[0] == sequence:
                return self.full_cache[1]
            from PyQt6.QtCore import QBuffer, QIODevice
            from PyQt6.QtGui import QImage, QPainter
            crop = QImage.fromData(data, "PNG")
            if crop.isNull() or x < 0 or y < 0 or x+crop.width() > width or y+crop.height() > height:
                raise ValueError("Invalid native crop")
            if x == 0 and y == 0 and (crop.width(), crop.height()) == (width, height):
                return data
            image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(0)
            painter = QPainter(image)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.drawImage(x, y, crop)
            painter.end()
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            if not image.save(buffer, "PNG", 90):
                raise RuntimeError("Could not encode compatibility frame")
            full = bytes(buffer.data())
            self.full_cache = (sequence, full)
            return full

    @staticmethod
    def _reply(conn, status, content_type, body, method="GET", headers=""):
        header = (
            f"HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {len(body)}\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\nX-Content-Type-Options: nosniff\r\n"
            "Referrer-Policy: no-referrer\r\nX-Frame-Options: DENY\r\n"
            f"{headers}"
            "Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'\r\n\r\n"
        ).encode("ascii")
        conn.sendall(header)
        if method != "HEAD" and body:
            conn.sendall(body)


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


class NativeRenderer:
    """Native FTL draw methods on a transparent, OBS-sized QImage.

    No QWidget backing-store copy or desktop DPI scaling. One latest-only
    encoder worker crops the real alpha bounds (including perspective/glow).
    """
    def __init__(self, source, publish=None):
        from PyQt6.QtCore import Qt
        # Check private renderer compatibility before allocating the widget.
        if not hasattr(source, "cfg") or not hasattr(source, "playback"):
            raise AttributeError("Native FTL renderer unavailable")

        class OffscreenOverlay(type(source)):
            def apply_geometry(self):
                pass

            def tuck(self, away):
                pass

            def keep_on_top(self):
                pass

            def harden_window(self):
                pass

            def place_window(self):
                pass

        self.source = source
        self.widget = OffscreenOverlay(copy.deepcopy(source.cfg), {"bureau": {}},
                                       source.windowing, clock=source.clock)
        self.widget.timer.stop()
        self.widget.top_timer.stop()
        self.widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.signature = None
        self.layout_signature = None
        self.lines = None
        self.condition = threading.Condition()
        self.pending = None
        self.result = None
        self.generation = 0
        self.closed = False
        self.error = None
        self.publish = publish
        self.worker = threading.Thread(target=self._encode, name="FTL-OBS-PNG", daemon=True)
        self.worker.start()

    def invalidate(self, clear=None):
        with self.condition:
            self.generation += 1
            self.pending = self.result = None
            if clear:
                clear()

    def close(self):
        with self.condition:
            self.closed = True
            self.pending = None
            self.condition.notify()
        self.worker.join(timeout=1)
        self.widget.deleteLater()

    def sync(self, display, clear=None):
        s, w = self.source, self.widget
        # Only playback/lyrics data are live. Native placement/effects are OBS's
        # own config, independent of desktop settings, zones, screen and HUD hooks.
        cfg = {key: display[key] for key in DISPLAY_DEFAULTS
               if key not in ("resolution", "fps", "offset_ms")}
        cfg["edit_model"] = effective_edit_model(display, s)
        size_key = display_size_key(display, s)
        # 2.3.0 models read the shared scale; 2.3.1 reads block_scale/paper_scale.
        if size_key != "scale" and size_key not in s.cfg:
            cfg["scale"] = cfg[size_key]
        cfg["offset"] = float(s.cfg.get("offset", 0)) + display["offset_ms"] / 1000
        size = RESOLUTIONS[display["resolution"]]
        track_key = s.track_key if s.track is not None else None
        translation = tuple(line.translation for line in s.lines) if cfg["translation"] else ()
        layout = (track_key, s.state, size, cfg["mode"], cfg["position"],
                  cfg["font"], cfg["scale"], cfg["stack"], cfg["translation"], translation,
                  cfg["edit_model"], cfg["edit_side"], cfg[size_key])
        signature = (layout, cfg, display["fps"])
        changed = self.signature != signature or self.lines is not s.lines
        relayout = self.layout_signature != layout or self.lines is not s.lines
        w.cfg = cfg
        if (w.width(), w.height()) != size:
            w.resize(*size)
        for name in ("playback", "track", "track_key", "track_changed_at",
                     "card_since", "cover_img", "lines", "times", "word_sync",
                     "word_lines", "state", "playing", "accent", "upgrading",
                     "beat_t", "beat_k"):
            setattr(w, name, getattr(s, name))
        w.user_hidden = False
        w.in_game = False
        w.addon_manager = None
        if relayout:
            track_changed = self.layout_signature is None or self.layout_signature[0] != track_key
            w.reset_layout()
            w._hero_cache.clear()
            w._card_fonts = None
            w._card_rect = None
            w.particles = []
            if track_changed:
                w.alpha = 0.0
                w._halo_cache.clear()
                w._path_cache.clear()
        if changed:
            # Toggling tilt (or colour/style) does NOT randomize positions.
            if not cfg["particles"]:
                w.particles = []
            if cfg["title_drop"] == "never":
                w.flash = None
            self.signature = signature
            self.layout_signature = layout
            self.lines = s.lines
            self.invalidate(clear)
        w.tick(max(0.0, min(0.1, w.clock()-w.last_tick)))
        return changed

    def image(self):
        from PyQt6.QtGui import QImage, QPainter
        from followthelyrics.overlay.window import PREV_ALPHA, animation
        w = self.widget
        image = QImage(max(1, w.width()), max(1, w.height()),
                       QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        if w.alpha < .003:
            return image
        # Native paintEvent orchestration, with FTL's actual draw routines; the
        # painter directly targets our raster rather than a hidden QWidget.
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        try:
            now, pos = w.clock(), w.position()
            if w.state == "ok" and w.lines and w.lyrics_gate:
                model = w.edit_model() if supports_edit_templates(w) else None
                if w.column_mode():
                    w.draw_column(p, now, pos)
                elif model is not None:
                    w.draw_model(p, model, now, pos)
                else:
                    for e, t in w.exiting:
                        k = animation.clamp((now-t)/.4)
                        a = PREV_ALPHA * w.done_fade(e["idx"], pos) * (1-k)
                        w.draw_entry(p, e, a, .88-.06*k, 0, -14*k, "prev", pos)
                    if w.prev:
                        k = animation.ease_out(animation.clamp((now-w.prev["prev_since"])/.3))
                        a = animation.lerp(1.0, PREV_ALPHA, k) * w.done_fade(w.prev["idx"], pos)
                        w.draw_entry(p, w.prev, a, animation.lerp(1.0, .88, k), 0, 0, "prev", pos)
                    if w.cur:
                        w.draw_current(p, w.cur, now, pos)
                w.draw_flash(p, pos)
            w.draw_particles(p)
            w.draw_card(p)
        finally:
            p.end()
        return image

    def submit(self):
        if self.error:
            raise RuntimeError(self.error)
        # When compression cannot keep up, do not waste GUI time drawing more
        # frames into an already-full one-slot queue.
        with self.condition:
            if self.pending is not None and time.monotonic() - self.pending[1] < .034:
                return
        captured_at = time.monotonic()
        image = self.image()
        with self.condition:
            self.pending = (self.generation, captured_at, image)
            self.condition.notify()

    @staticmethod
    def encode_image(image):
        import numpy as np
        import sys
        from PyQt6.QtCore import QBuffer, QIODevice
        width, height = image.width(), image.height()
        ptr = image.constBits()
        ptr.setsize(image.sizeInBytes())
        alpha = np.frombuffer(ptr, dtype=np.uint8).reshape(height, image.bytesPerLine())
        alpha = alpha[:, (3 if sys.byteorder == "little" else 0):width*4:4]
        rows = np.flatnonzero(alpha.any(axis=1))
        if not len(rows):
            return b"", ()
        cols = np.flatnonzero(alpha.any(axis=0))
        x, y = int(cols[0]), int(rows[0])
        crop = image.copy(x, y, int(cols[-1])-x+1, int(rows[-1])-y+1)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not crop.save(buffer, "PNG", 90):
            raise RuntimeError("Qt PNG encoding failed")
        return bytes(buffer.data()), (width, height, x, y)

    def _encode(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.pending is not None)
                if self.closed:
                    return
                generation, at, image = self.pending
                self.pending = None
            try:
                data, geometry = self.encode_image(image)
                with self.condition:
                    if not self.closed and generation == self.generation:
                        self.result = (at, data, geometry)
                        if self.publish:
                            self.publish(data, geometry, at)
            except Exception as exc:
                self.error = str(exc)
                return


class Integration:
    def __init__(self, app_api):
        self.api = app_api
        self.settings = parse_settings(app_api.get_settings())
        self.display, self.first_display = load_display(app_api.data_dir, self.settings)
        self.settings["offset_ms"] = self.display["offset_ms"]
        self.fallback = CallbackPlayback()
        self.overlay = None
        self.renderer = None
        self.native_error = None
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
        self.stop_renderer()
        if self.server:
            self.server.stop()
            self.server = None

    def stop_renderer(self):
        if self.renderer is not None:
            self.renderer.close()
            self.renderer = None
        if self.server:
            self.server.set_native(False)

    def configure(self, raw):
        old_port = self.settings["port"]
        self.settings = parse_settings(raw)
        self.settings["offset_ms"] = self.display["offset_ms"]
        self.native_error = None
        if old_port != self.settings["port"]:
            self.start()
        self.tick()

    def set_display(self, changes):
        values = parse_display(dict(self.display, **changes))
        save_display(self.api.data_dir, values)
        self.display = values
        self.first_display = False
        self.settings["offset_ms"] = values["offset_ms"]
        self.native_error = None
        if timer is not None:
            timer.setInterval(16 if values["fps"] == 60 else 33)
        self.tick()

    def copy_desktop(self):
        if self.overlay is None or not hasattr(self.overlay, "cfg"):
            return
        self.set_display(desktop_appearance(self.overlay.cfg))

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

        # First use snapshots the desktop appearance once (never live-linked).
        if self.first_display and self.overlay is not None and hasattr(self.overlay, "cfg"):
            try:
                if self.display["mode"] != "legacy":
                    self.display = parse_display(dict(self.display, **desktop_appearance(self.overlay.cfg)))
                save_display(self.api.data_dir, self.display)
                self.first_display = False
            except OSError as exc:
                self.api.log(f"Cannot save OBS display profile: {exc}")
                self.first_display = False

        if self.display["mode"] == "legacy" or self.overlay is None:
            self.stop_renderer()
            return
        if self.renderer is not None and self.renderer.source is not self.overlay:
            self.stop_renderer()
        if self.native_error is self.overlay:
            self.mode = "Legacy browser mode (native renderer unavailable)"
            return
        try:
            self.server.set_native(True)
            template = (" · " + EDIT_TEMPLATES[effective_edit_model(self.display, self.overlay)]
                        if self.display["mode"] == "edit" else "")
            self.mode = f"OBS {self.display['mode'].title()}{template} · {self.display['fps']} FPS target"
            if now - self.server.last_client > 2:
                if self.renderer is not None:
                    self.renderer.close()
                    self.renderer = None
                    self.server.clear_native()
                return
            if self.renderer is None:
                self.renderer = NativeRenderer(self.overlay, self.server.publish_native)
            self.renderer.sync(self.display, self.server.clear_native)
            self.renderer.submit()
        except (AttributeError, RuntimeError, TypeError, ValueError, IndexError, KeyError) as exc:
            self.stop_renderer()
            self.native_error = self.overlay
            self.mode = "Legacy browser mode (native renderer unavailable)"
            self.api.log(f"OBS native renderer unavailable: {exc}")


def on_enable(app_api):
    global api, service, timer
    from PyQt6.QtCore import QTimer, Qt
    api = app_api
    service = Integration(app_api)
    timer = QTimer()
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.setInterval(POLL_MS if service.display["fps"] == 60 else 33)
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
    from PyQt6.QtCore import QTimer, QUrl, Qt, QSignalBlocker, pyqtSignal
    from PyQt6.QtGui import QDesktopServices, QColor, QFontDatabase
    from PyQt6.QtWidgets import (QApplication, QWidget, QLabel, QLineEdit,
                                 QVBoxLayout, QHBoxLayout, QPushButton, QButtonGroup,
                                 QFrame, QSlider, QSpinBox, QListWidget, QListWidgetItem)

    # FTL provides these theme-aware components through its addon UI API.
    # A small Qt fallback keeps the controls usable if an older/forked host omits them.
    class BasicCard(QFrame):
        def __init__(self, title=None, hint=None):
            super().__init__()
            self.setProperty("role", "card")
            self.lay = QVBoxLayout(self)
            self.lay.setContentsMargins(24, 22, 24, 22)
            self.lay.setSpacing(14)
            if title:
                label = QLabel(title)
                label.setProperty("role", "cardtitle")
                self.lay.addWidget(label)
            if hint:
                label = QLabel(hint)
                label.setProperty("role", "hint")
                label.setWordWrap(True)
                self.lay.addWidget(label)

        def add_row(self, label, widget, hint=None):
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            labels = QVBoxLayout()
            labels.addWidget(QLabel(label))
            if hint:
                tip = QLabel(hint)
                tip.setProperty("role", "hint")
                tip.setWordWrap(True)
                labels.addWidget(tip)
            line.addLayout(labels, 1)
            line.addWidget(widget)
            self.lay.addWidget(row)
            return row

    class BasicSegment(QWidget):
        changed = pyqtSignal(str)

        def __init__(self, options):
            super().__init__()
            self.keys = list(options)
            self.labels = list(options.values())
            self.buttons = {}
            row = QHBoxLayout(self)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(4)
            self.group = QButtonGroup(self)
            for key, label in options.items():
                b = QPushButton(label)
                b.setCheckable(True)
                self.group.addButton(b)
                self.buttons[key] = b
                b.clicked.connect(lambda _, k=key: self.changed.emit(k))
                row.addWidget(b)
            self.set_value(self.keys[0])

        def set_value(self, key):
            if key in self.buttons:
                self.buttons[key].setChecked(True)

    def basic_button(label, role="ghost"):
        b = QPushButton(label)
        b.setProperty("role", role)
        return b

    def basic_toggle():
        b = QPushButton("Off")
        b.setCheckable(True)
        b.toggled.connect(lambda on: b.setText("On" if on else "Off"))
        return b

    toolkit = getattr(ui, "widgets", None)
    card_type = getattr(ui, "Card", BasicCard)
    button = getattr(ui, "button", basic_button)
    segment_type = getattr(toolkit, "Segmented", BasicSegment)
    toggle_type = getattr(toolkit, "Toggle", basic_toggle)
    mode_type = getattr(toolkit, "ModeCard", None)
    color_type = getattr(toolkit, "ColorCard", None)

    root = QWidget()
    root.setObjectName("obs_tab")
    layout = QVBoxLayout(root)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(14)
    controls, rows, card_groups = {}, {}, {}
    syncing = False
    last_native = "edit"
    loaded = None

    def section(name, title, hint=None):
        card = card_type(title, hint)
        card.setObjectName("obs_section_" + name)
        layout.addWidget(card)
        return card

    def hint_label(text=""):
        label = QLabel(text)
        label.setProperty("role", "hint")
        label.setWordWrap(True)
        return label

    def add_row(card, key, title, widget, hint=None):
        # Record the separator as well so conditional rows do not leave stray lines.
        before = card.lay.count()
        row = card.add_row(title, widget, hint)
        added = [card.lay.itemAt(i).widget() for i in range(before, card.lay.count())]
        rows[key] = [w for w in added if w is not None]
        return row

    def show_row(key, visible):
        for widget in rows.get(key, []):
            widget.setVisible(visible)

    def save(key, value):
        if syncing or not service:
            return
        try:
            if service.display.get(key) != value:
                service.set_display({key: value})
            feedback.setText("")
        except (OSError, ValueError) as exc:
            feedback.setText(f"Could not save setting: {exc}")
        update_controls()

    def segment(card, key, title, options, hint=None, handler=None):
        control = segment_type(options)
        control.setObjectName("obs_" + key)
        control.setAccessibleName(title)
        controls[key] = control
        control.changed.connect(handler or (lambda value: save(key, value)))
        add_row(card, key, title, control, hint)
        return control

    def toggle(card, key, title, hint=None, handler=None):
        control = toggle_type()
        control.setObjectName("obs_" + key)
        control.setAccessibleName(title)
        controls[key] = control
        control.toggled.connect(handler or (lambda value: save(key, value)))
        add_row(card, key, title, control, hint)
        return control

    def choices(card, key, options, build):
        row = QHBoxLayout()
        row.setSpacing(12)
        group = QButtonGroup(root)
        card_groups[key] = (group, {})
        for value, title, desc in options:
            control = build(value, title, desc)
            control.setObjectName(f"obs_{key}_{value}")
            control.setAccessibleName(title)
            control.setAccessibleDescription(desc)
            control.setCheckable(True)
            group.addButton(control)
            control.clicked.connect(lambda _=False, k=value: save(key, k))
            card_groups[key][1][value] = control
            row.addWidget(control, 1)
        card.lay.addLayout(row)

    def mode_card(key, title, desc):
        if mode_type is not None:
            # FTL 2.2 has the mode cards, but not the newer template previews.
            return mode_type(key, title, desc)
        b = button(title + "\n" + desc)
        b.setMinimumHeight(100)
        return b

    def album_colors():
        palette = getattr(getattr(service, "overlay", None), "accent", None)
        return palette[:3] if palette else [QColor("#f4f4f2")]

    def color_card(key, title, desc):
        if color_type is not None:
            return color_type(key, title, desc, album_colors if key == "album"
                              else lambda: [QColor("white")])
        return button(title)

    connection = section("source", "OBS Browser Source",
                         "Stream lyrics without showing them on your gameplay screen.")
    status = hint_label()
    status.setObjectName("obs_status")
    connection.lay.addWidget(status)
    url = QLineEdit()
    url.setReadOnly(True)
    url.setObjectName("obs_url")
    url.setAccessibleName("OBS Browser Source URL")
    connection.lay.addWidget(url)
    actions = QHBoxLayout()
    actions.setSpacing(10)
    copy = button("Copy URL", "main")
    preview = button("Open preview")
    hide = button("Hide desktop lyrics")
    retry = button("Retry server")
    for action in (copy, preview, hide, retry):
        actions.addWidget(action)
    actions.addStretch(1)
    connection.lay.addLayout(actions)
    guide = hint_label()
    connection.lay.addWidget(guide)
    feedback = hint_label()
    connection.lay.addWidget(feedback)
    copy.clicked.connect(lambda: QApplication.clipboard().setText(url.text()))
    preview.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url.text())))
    retry.clicked.connect(lambda: service.start() if service and not service.server else None)

    modes = section("mode", "Display mode", "Hover over a card to preview the animation.")
    choices(modes, "mode", (
        ("classic", "Classic", "Lyrics in a steady column."),
        ("typewriter", "Typewriter", "Words appear as they are sung."),
        ("edit", "Edit", "Dynamic lyrics across the screen."),
    ), mode_card)

    def legacy_changed(on):
        save("mode", "legacy" if on else last_native)

    toggle(modes, "legacy", "Legacy browser mode",
           "Use the older HTML renderer instead of FTL’s native effects.", legacy_changed)
    copy_style = button("Copy current FTL appearance")
    copy_style.setObjectName("obs_copy_appearance")
    modes.lay.addWidget(copy_style)

    def copy_appearance():
        if service:
            try:
                service.copy_desktop()
                feedback.setText("")
            except (OSError, ValueError) as exc:
                feedback.setText(f"Could not save setting: {exc}")
            update_controls()

    copy_style.clicked.connect(copy_appearance)

    templates = section("templates", "Edit template")
    template_hint = hint_label("Original is available. Block and Paper cutout require FTL 2.3.0 or later.")
    templates.lay.addWidget(template_hint)
    choices(templates, "edit_model", (
        ("original", "Original", "Glowing lyrics and 3D perspective."),
        ("block", "Block", "Punchy word blocks and a moving camera."),
        ("paper", "Paper cutout", "Handwritten words on torn paper."),
    ), mode_card)
    toggle(templates, "block_album", "Album colours",
           "Bold words in Block take colours from the album cover.")

    placement = section("placement", "Placement and size")
    positions = {"left": "Left", "center": "Center", "right": "Right"}

    def change_position(value):
        if service:
            key = "edit_side" if display_size_key(service.display, service.overlay) != "scale" else "position"
            save(key, value)

    segment(placement, "position", "Position", positions, handler=change_position)
    original_hint = hint_label("Original Edit places lyrics dynamically across the OBS canvas.")
    placement.lay.addWidget(original_hint)
    scale = QSlider(Qt.Orientation.Horizontal)
    scale.setObjectName("obs_scale")
    scale.setAccessibleName("Text size")
    scale.setRange(70, 160)
    scale.setSingleStep(5)
    scale.setPageStep(10)
    scale.setFixedWidth(220)
    scale_label = QLabel("100 %")
    scale_label.setProperty("role", "value")
    scale_label.setFixedWidth(54)
    scale_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    size_box = QWidget()
    size_row = QHBoxLayout(size_box)
    size_row.setContentsMargins(0, 0, 0, 0)
    size_row.addWidget(scale)
    size_row.addWidget(scale_label)
    add_row(placement, "scale", "Text size", size_box)

    def size_changed(value):
        scale_label.setText(f"{value} %")
        if service and not syncing and not scale.isSliderDown():
            save(display_size_key(service.display, service.overlay), value / 100)

    scale.valueChanged.connect(size_changed)
    scale.sliderReleased.connect(lambda: size_changed(scale.value()))

    colors = section("colours", "Text colours")
    choices(colors, "color", (
        ("album", "Album colours", "Colours from the cover art."),
        ("white", "Glowing white", "White lyrics with a soft halo."),
    ), color_card)

    effects = section("effects", "Animation and effects")
    segment(effects, "style", "Word animation",
            {"kinetic": "Kinetic", "karaoke": "Karaoke", "simple": "Simple"})
    toggle(effects, "tilt", "3D side perspective",
           "Native perspective for Original and Block.")
    toggle(effects, "stack", "Stack words", "Original Edit only.")
    toggle(effects, "beat", "Beat pulse")
    toggle(effects, "particles", "Word particles")
    toggle(effects, "translation", "Translations", "When available.")
    toggle(effects, "card", "Track card")
    segment(effects, "title_drop", "Title flash", {"always": "On", "never": "Off"})

    fonts = section("font", "Font")
    font_search = QLineEdit()
    font_search.setObjectName("obs_font_search")
    font_search.setPlaceholderText("Search fonts…")
    font_search.setClearButtonEnabled(True)
    fonts.lay.addWidget(font_search)
    font_list = QListWidget()
    font_list.setObjectName("obs_font")
    font_list.setAccessibleName("Lyric font")
    font_list.setFixedHeight(184)
    font_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
    fonts.lay.addWidget(font_list)
    installed = sorted(QFontDatabase.families(), key=str.casefold)

    def update_fonts():
        selected = service.display["font"] if service else DISPLAY_DEFAULTS["font"]
        query = font_search.text().casefold()
        items = sorted(set(installed + [selected]), key=str.casefold)
        with QSignalBlocker(font_list):
            font_list.clear()
            for name in items:
                if query in name.casefold():
                    item = QListWidgetItem(name)
                    font_list.addItem(item)
                    if name == selected:
                        font_list.setCurrentItem(item)

    font_search.textChanged.connect(lambda _: update_fonts())
    font_list.currentItemChanged.connect(
        lambda item, _: save("font", item.text()) if item is not None else None)

    output = section("output", "OBS output")
    segment(output, "resolution", "Canvas",
            {"1280x720": "720p", "1920x1080": "1080p",
             "2560x1440": "1440p", "1080x1920": "Vertical"})
    segment(output, "fps", "Frame rate", {"30": "30 FPS", "60": "60 FPS"},
            "60 FPS target for smoother animation.", lambda v: save("fps", int(v)))
    offset = QSpinBox()
    offset.setObjectName("obs_offset_ms")
    offset.setRange(-10000, 10000)
    offset.setSingleStep(25)
    offset.setSuffix(" ms")
    offset.setAccessibleName("Sync offset")
    add_row(output, "offset_ms", "Sync offset", offset, "Positive values show lyrics earlier.")
    offset.editingFinished.connect(lambda: save("offset_ms", offset.value()))
    layout.addStretch()

    def select(group_key, value):
        group, cards = card_groups[group_key]
        # An empty selection is allowed when legacy mode is active.
        group.setExclusive(False)
        for key, card in cards.items():
            card.setChecked(key == value)
        group.setExclusive(True)

    def update_controls():
        nonlocal syncing, loaded, last_native
        if not service:
            return
        values = service.display
        supported = supports_edit_templates(service.overlay)
        native = values["mode"] != "legacy"
        editing = values["mode"] == "edit"
        template = effective_edit_model(values, service.overlay)
        model_active = editing and template != "original"
        size_key = display_size_key(values, service.overlay)
        snapshot = (dict(values), supported)
        syncing = True
        try:
            if native:
                last_native = values["mode"]
            if loaded != snapshot:
                loaded = snapshot
                select("mode", values["mode"])
                select("edit_model", template)
                select("color", values["color"])
                for key in ("legacy", "block_album", "tilt", "stack", "beat",
                            "particles", "translation", "card"):
                    control = controls[key]
                    # Do not block toggled: native Toggle animates on this signal.
                    control.setChecked(not native if key == "legacy" else values[key])
                for key in ("style", "title_drop", "resolution", "fps"):
                    controls[key].set_value(str(values[key]))
                controls["position"].set_value(values["edit_side" if model_active else "position"])
                with QSignalBlocker(scale):
                    scale.setRange(30 if model_active else 70, 160)
                    scale.setValue(round(values[size_key] * 100))
                scale_label.setText(f"{scale.value()} %")
                with QSignalBlocker(offset):
                    offset.setValue(values["offset_ms"])
                update_fonts()
            templates.setVisible(editing)
            template_hint.setVisible(editing and not supported)
            for key, card in card_groups["edit_model"][1].items():
                card.setVisible(supported)
                card.setEnabled(supported)
            show_row("block_album", model_active and template == "block")
            placement.setVisible(native)
            show_row("position", native and (not editing or model_active))
            original_hint.setVisible(editing and not model_active)
            colors.setVisible(native and not model_active)
            effects.setVisible(native)
            show_row("style", native and not model_active and values["mode"] != "typewriter")
            show_row("tilt", editing and template in ("original", "block"))
            show_row("stack", editing and template == "original")
            fonts.setVisible(native and (not model_active or values["translation"]))
            # A legacy source still needs sync offset; only native canvas/FPS are irrelevant.
            show_row("resolution", native)
            show_row("fps", native)
            copy_style.setEnabled(service.overlay is not None and hasattr(service.overlay, "cfg"))
            width, height = RESOLUTIONS[values["resolution"]]
            guide.setText(f"In OBS, paste the URL into a Browser source at {width} × {height}, "
                          f"{values['fps']} FPS. Keep the URL private." if native else
                          "In OBS, paste the URL into a Browser source. Adjust legacy styling in General.")
        finally:
            syncing = False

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
        retry.setVisible(bool(service and not running))
        status.setText(f"Ready · {service.mode}" if running else
                       (service.error if service else "Addon disabled"))
        update_controls()
        app = controller()
        hide.setEnabled(app is not None)
        hide.setText("Show desktop lyrics" if app and app.overlay.user_hidden else "Hide desktop lyrics")
        if colors.isVisible():
            for card in card_groups["color"][1].values():
                card.update()

    def animate():
        if root.isVisible():
            for key in ("mode", "edit_model"):
                for card in card_groups[key][1].values():
                    if card.isVisible() and callable(getattr(card, "alive", None)) and card.alive():
                        card.update()

    hide.clicked.connect(toggle_desktop)
    refresh_timer = QTimer(root)
    refresh_timer.setInterval(500)
    refresh_timer.timeout.connect(refresh)
    refresh_timer.start()
    animation_timer = QTimer(root)
    animation_timer.setInterval(33)
    animation_timer.timeout.connect(animate)
    animation_timer.start()
    refresh()
    return [root]
