import bisect
import json
import math
import re
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlencode, urlsplit

TARGET = 'ftl_addon_discord_presence'
DEFAULTS = {
    'status_format': '{artist} - {title}', 'rotate': False,
    'rotation_formats': '{artist} - {title}|{album}|{platform}',
    'experimental_live_lyrics': False, 'scroll': False, 'scroll_width': '32',
    'instrumental': '', 'interval': '5', 'custom_buttons': False,
    'button1_label': 'Links', 'button1_url': 'https://linktr.ee/FollowTheLyrics',
    'button2_label': '', 'button2_url': '', 'song_button': False,
    'logo_url': '', 'large_hover': '', 'small_hover': '', 'platform': False,
    'click_song': False, 'click_artist': False,
}
_LOCK = threading.RLock()
_api = _target = _original = _wrapper = _original_gap = _patched_gap = None
_stop = _worker = None
_settings = dict(DEFAULTS)
_lines = OrderedDict()
_track = None
_epoch = time.monotonic()
_preview = None


def clean(value):
    return ' '.join(str(value or '').split())


def number(value, default=None):
    try:
        val = float(value)
        return val if math.isfinite(val) else default
    except (ValueError, TypeError, OverflowError):
        return default


def interval(settings):
    return max(5.0, min(120.0, number(settings.get('interval'), 5.0)))


def validated(settings):
    return {k: settings.get(k, v) if type(settings.get(k, v)) is type(v) else v
            for k, v in DEFAULTS.items()}


def platform_name(track):
    app = clean(track.get('app'))
    low = app.lower()
    for key, name in [('spotify', 'Spotify'), ('youtube', 'YouTube'), ('deezer', 'Deezer'),
                      ('itunes', 'iTunes'), ('apple', 'Apple Music'), ('vlc', 'VLC'),
                      ('tidal', 'TIDAL'), ('foobar', 'foobar2000'), ('radio', 'Radio'),
                      ('firefox', 'Firefox'), ('chrome', 'Chrome'), ('msedge', 'Edge')]:
        if key in low:
            return name
    return app or 'Music player'


def fields(track, lyric=''):
    return dict(artist=clean(track.get('artist')), title=clean(track.get('title')),
                album=clean(track.get('album')), platform=platform_name(track),
                lyric=clean(lyric))


def format_text(template, values):
    return clean(re.sub(r'\{([a-z_]+)\}', lambda m: values.get(m[1], m[0]), str(template)))


def clip(text, limit=128):
    text = clean(text)
    return (text[:limit-1] + '…' if len(text) > limit else text) if len(text) >= 2 else None


def https_url(value, limit=256):
    value = str(value or '').strip()
    if len(value) > limit or any(c.isspace() or ord(c) < 32 for c in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme == 'https' and parsed.hostname and not parsed.username and not parsed.password:
            return value
    except ValueError:
        pass
    return None


def search_url(track, artist_only=False):
    if not artist_only:
        for field in ('track_url', 'song_url', 'url'):
            url = https_url(track.get(field))
            if url:
                return url
    else:
        url = https_url(track.get('artist_url'))
        if url:
            return url
    vals = fields(track)
    query = vals['artist'] if artist_only else clean(vals['artist'] + ' ' + vals['title'])
    if not query:
        return None
    app = vals['platform']
    if app == 'Spotify':
        from urllib.parse import quote
        return https_url('https://open.spotify.com/search/' + quote(query, safe=''))
    return https_url('https://www.youtube.com/results?' + urlencode({'search_query': query}))


def current_line(track, now, cache):
    if not track or not track.get('playing'):
        return '', False
    entry = cache.get(str(track.get('key')))
    if not entry or not entry[0]:
        return '', False
    starts, lines = entry
    position = number(track.get('position'))
    seen = number(track.get('seen_at'))
    if position is None or seen is None:
        return '', False
    position = max(0, position + max(0, now - seen))
    duration = number(track.get('duration'))
    if duration and position >= duration:
        return '', False
    idx = bisect.bisect_right(starts, position) - 1
    if idx < 0:
        return '', True
    start, end, text = lines[idx]
    if end is None or end <= start:
        end = start + 12
    if idx + 1 < len(starts):
        end = min(end, starts[idx + 1])
    return (text if position < end else ''), True


def render(activity, track, settings, lyric='', gap=False, tick=0, original_logo=None):
    if not activity or not track or not track.get('playing'):
        return activity
    result = dict(activity)
    assets = dict(activity.get('assets') or {})
    vals = fields(track, lyric if settings['experimental_live_lyrics'] else '')
    fallback = clip(' - '.join(v for v in (vals['artist'], vals['title']) if v))
    templates = [settings['status_format']]
    if settings['rotate']:
        templates = [t.strip() for t in settings['rotation_formats'].split('|') if t.strip()] or templates
    options = [clip(format_text(t, vals), 2048) for t in templates]
    options = [t for t in options if t] or [fallback]
    status = options[tick % len(options)]
    if settings['experimental_live_lyrics']:
        if lyric:
            status = lyric
        elif gap and settings['instrumental']:
            status = format_text(settings['instrumental'], vals) or status
    if settings['scroll'] and status:
        width = int(max(12, min(80, number(settings['scroll_width'], 32))))
        if len(status) > width:
            belt = status + '  |  '
            offset = (tick * 4) % len(belt)
            status = (belt + belt)[offset:offset + width]
    status = clip(status)
    if status:
        title = clip(vals['title'])
        artist = clip(vals['artist'])
        lyric_mode = settings['experimental_live_lyrics'] and bool(lyric or (gap and settings['instrumental']))
        if not lyric_mode and not settings['scroll'] and vals['title'] and vals['title'] in status:
            result['details'] = status
            result['status_display_type'] = 2
            if artist:
                result['state'] = artist
        else:
            result['details'] = title or result.get('details')
            result['state'] = status
            result['status_display_type'] = 1
    if settings['platform']:
        old = assets.get('small_text') or 'FollowTheLyrics'
        assets['small_text'] = clip(f'{old} | {vals["platform"]}')
    logo = https_url(settings['logo_url'])
    if logo:
        if assets.get('large_image') in (None, '', original_logo):
            assets['large_image'] = logo
        assets['small_image'] = logo
    for key, setting in [('large_text','large_hover'), ('small_text','small_hover')]:
        if settings[setting]:
            text = clip(format_text(settings[setting], vals))
            if text:
                assets[key] = text
    if assets:
        result['assets'] = assets
    buttons = list(result.get('buttons') or [])[:2]
    if settings['custom_buttons']:
        buttons = []
        for i in (1, 2):
            label = clean(settings[f'button{i}_label'])[:32]
            url = https_url(settings[f'button{i}_url'])
            if label and url:
                buttons.append(dict(label=label, url=url))
    song_url = search_url(track)
    if settings['song_button'] and len(buttons) < 2 and song_url:
        if not any(b.get('url') == song_url for b in buttons):
            buttons.append(dict(label='Find song', url=song_url))
    if buttons:
        result['buttons'] = buttons
    else:
        result.pop('buttons', None)
    if settings['click_song'] and song_url and result.get('details'):
        result['details_url'] = song_url
    if settings['click_artist'] and clip(vals['artist']) and result.get('state') == clip(vals['artist']):
        url = search_url(track, True)
        if url:
            result['state_url'] = url
    return result


def wake(module):
    presence = getattr(module, '_presence', None)
    if presence is not None and getattr(presence, 'wake', None) is not None:
        presence.wake.set()


def apply_gap():
    global _patched_gap
    if _target is not None and getattr(_target, 'MIN_GAP', None) == _patched_gap:
        _patched_gap = max(_original_gap, interval(_settings))
        _target.MIN_GAP = _patched_gap


def restore():
    global _target, _original, _wrapper, _original_gap, _patched_gap
    if _target is not None:
        if getattr(_target, 'build_activity', None) is _wrapper:
            _target.build_activity = _original
        if getattr(_target, 'MIN_GAP', None) == _patched_gap:
            _target.MIN_GAP = _original_gap
    _target = _original = _wrapper = _original_gap = _patched_gap = None


def attach():
    global _target, _original, _wrapper, _original_gap, _patched_gap
    with _LOCK:
        if _api is None:
            return
        module = sys.modules.get(TARGET)
        if module is _target and _wrapper is not None:
            return
        restore()
        original = getattr(module, 'build_activity', None)
        gap = getattr(module, 'MIN_GAP', None)
        if not callable(original) or not isinstance(gap, (int, float)) or not math.isfinite(gap):
            return

        def build(track, *args, **kwargs):
            global _preview
            activity = original(track, *args, **kwargs)
            with _LOCK:
                if _wrapper is not build:
                    return activity
                if not activity:
                    _preview = None
                    return activity
                try:
                    lyric, known = current_line(track, time.time(), _lines)
                    tick = int(max(0, time.monotonic() - _epoch) / interval(_settings))
                    result = render(activity, track, _settings, lyric, known and not lyric,
                                    tick, getattr(module, 'LOGO_URL', None))
                    _preview = result
                    return result
                except Exception as exc:
                    if _api is not None:
                        _api.log('RPC+ rendering failed: ' + str(exc))
                    return activity

        _target, _original, _wrapper = module, original, build
        _original_gap, _patched_gap = gap, max(gap, interval(_settings))
        module.MIN_GAP = _patched_gap
        module.build_activity = build
        _api.log('RPC+ attached to Discord Rich Presence')
        wake(module)


def poll(stop):
    last = time.monotonic()
    while not stop.wait(0.5):
        with _LOCK:
            if stop.is_set() or _stop is not stop:
                return
            attach()
            now = time.monotonic()
            if now - last >= interval(_settings):
                last = now
                if (_settings['rotate'] or _settings['scroll'] or _settings['experimental_live_lyrics']):
                    wake(_target)


def on_enable(api):
    global _api, _settings, _stop, _worker, _epoch
    with _LOCK:
        _api = api
        _settings = validated(api.get_settings())
        _epoch = time.monotonic()
        _lines.clear()
        attach()
        if _target is None:
            api.log('RPC+ is waiting for Discord Rich Presence')
        _stop = threading.Event()
        _worker = threading.Thread(target=poll, args=(_stop,), name='ftl-rpc-plus', daemon=True)
        _worker.start()


def on_track(track):
    global _track, _epoch
    with _LOCK:
        if not track or not _track or track.get('key') != _track.get('key'):
            _epoch = time.monotonic()
        _track = dict(track) if track else None
        if _track:
            _track['seen_at'] = time.time()
        attach()


def on_lyrics(key, lines):
    parsed = []
    for line in lines or ():
        if isinstance(line, dict):
            start = number(line.get('time'))
            if start is not None:
                parsed.append((start, number(line.get('end')), clean(line.get('text'))))
    parsed.sort(key=lambda x: x[0])
    with _LOCK:
        key = str(key)
        _lines[key] = (tuple(x[0] for x in parsed), tuple(parsed))
        _lines.move_to_end(key)
        while len(_lines) > 16:
            _lines.popitem(last=False)
        if _settings['experimental_live_lyrics']:
            wake(_target)


def on_settings_changed(settings):
    global _settings, _epoch
    with _LOCK:
        _settings = validated(settings)
        _epoch = time.monotonic()
        attach()
        apply_gap()
        wake(_target)


def on_disable():
    global _api, _stop, _worker, _track, _preview
    with _LOCK:
        if _stop is not None:
            _stop.set()
        worker, module = _worker, _target
        restore()
        _api = _stop = _worker = _track = _preview = None
        _lines.clear()
        wake(module)
    if worker is not None and worker is not threading.current_thread():
        worker.join(timeout=2)


def preset_path():
    return Path(_api.data_dir) / 'presets.json'


def load_presets():
    try:
        data = json.loads(preset_path().read_text(encoding='utf-8'))
        return {k: validated(v) for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def save_presets(data):
    path = preset_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)


def tab_widgets(ui):
    from PyQt6.QtCore import QTimer, Qt
    from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout,
        QLabel, QLineEdit, QPushButton, QWidget)

    manager = getattr(_api, '_manager', None)
    if manager is None or not callable(getattr(manager, 'set_settings', None)):
        return [QLabel('RPC+ requires the current FollowTheLyrics settings API.')]
    controls = {}
    cards = []
    header = ui.Card()
    heading = QLabel('Discord Rich Presence Extended')
    heading.setProperty('role', 'section')
    header.add(heading)
    info = QLabel('Requires Discord Rich Presence 1.1.5. Changes apply when saved. Live lyrics share text with Discord; experimental options may depend on the Discord client.')
    info.setWordWrap(True)
    header.add(info)
    cards.append(header)
    preview = ui.Card()
    label = QLabel('Member list preview')
    label.setProperty('role', 'section')
    preview.add(label)
    status = QLabel()
    detail = QLabel()
    for item in (status, detail):
        item.setWordWrap(True)
        item.setTextFormat(Qt.TextFormat.PlainText)
        preview.add(item)
    cards.append(preview)
    error = QLabel('')
    error.setWordWrap(True)
    error.setTextFormat(Qt.TextFormat.PlainText)
    header.add(error)

    groups = [('Status', ['status_format','rotate','rotation_formats','experimental_live_lyrics','scroll','scroll_width','instrumental','interval']),
              ('Buttons and links', ['custom_buttons','button1_label','button1_url','button2_label','button2_url','song_button','click_song','click_artist']),
              ('Artwork and metadata', ['logo_url','large_hover','small_hover','platform'])]
    manifest = json.loads(Path(__file__).with_name('manifest.json').read_text(encoding='utf-8'))
    labels = {s['key']: s['label'] for s in manifest['settings']}
    for title, keys in groups:
        card = ui.Card()
        caption = QLabel(title)
        caption.setProperty('role','section')
        card.add(caption)
        form = QFormLayout()
        for key in keys:
            value = _settings[key]
            if isinstance(value, bool):
                widget = QCheckBox(labels[key]); widget.setChecked(value)
                form.addRow(widget)
            else:
                widget = QLineEdit(value); widget.setMaxLength(2048)
                label = QLabel(labels[key]); label.setWordWrap(True)
                form.addRow(label, widget)
            controls[key] = widget
        content = QWidget(); content.setLayout(form); card.add(content)
        cards.append(card)
    help_label = QLabel('Formats: {artist}, {title}, {album}, {platform}, {lyric}. Lyric placeholder is only populated when experimental lyrics are enabled.')
    help_label.setWordWrap(True); cards[2].add(help_label)

    def values():
        return {k: w.isChecked() if isinstance(w, QCheckBox) else w.text() for k,w in controls.items()}

    def load(values):
        for k,w in controls.items():
            if isinstance(w, QCheckBox): w.setChecked(values[k])
            else: w.setText(values[k])

    def apply():
        try:
            data = values(); data['interval'] = str(interval(data))
            manager.set_settings(_api.addon_id, data)
            load(data); error.setText('Settings saved.')
        except Exception as exc:
            error.setText(str(exc))
    apply_button = QPushButton('Save settings'); apply_button.clicked.connect(apply); cards[-1].add(apply_button)
    preset = ui.Card(); title = QLabel('Presets'); title.setProperty('role','section'); preset.add(title)
    chooser = QComboBox(); name = QLineEdit(); name.setPlaceholderText('Preset name')
    preset.add(chooser); preset.add(name)
    row = QWidget(); buttons = QHBoxLayout(row); buttons.setContentsMargins(0,0,0,0)
    builtins = {'Classic': dict(DEFAULTS), 'Minimal': dict(DEFAULTS, status_format='{title}'),
                'Rotation': dict(DEFAULTS, rotate=True), 'Live lyrics (EXPERIMENTAL)': dict(DEFAULTS, experimental_live_lyrics=True)}
    def refresh():
        chooser.clear(); chooser.addItems(list(builtins) + sorted(load_presets()))
    def use():
        data = builtins.get(chooser.currentText()) or load_presets().get(chooser.currentText())
        if data: load(data); apply()
    def save():
        try:
            key = clean(name.text())[:80]
            if not key or key in builtins: raise ValueError('Enter a unique preset name.')
            data = load_presets(); data[key] = values(); save_presets(data); refresh(); chooser.setCurrentText(key)
            error.setText('Preset saved.')
        except Exception as exc: error.setText(str(exc))
    def delete():
        try:
            data = load_presets(); key = chooser.currentText()
            if key in data: del data[key]; save_presets(data); refresh()
        except Exception as exc: error.setText(str(exc))
    for text, callback in [('Apply preset',use),('Save preset',save),('Delete preset',delete)]:
        btn = QPushButton(text); btn.clicked.connect(callback); buttons.addWidget(btn)
    preset.add(row); refresh(); cards.append(preset)

    def update_preview():
        with _LOCK:
            active = _target is not None
            presence = getattr(_target, '_presence', None)
            track = getattr(presence, 'track', None) or _track
            track = dict(track) if track else None
            sample = not track or not track.get('playing')
            if sample:
                track = dict(title='Example Song', artist='Example Artist', album='Example Album', app='Spotify', playing=True)
            draft = values()
            lyric, known = current_line(track, time.time(), _lines)
            if sample: lyric = 'A sample line of synchronized lyrics'
            base = {'details':track.get('title'),'state':track.get('artist'),
                    'assets':{'large_text':track.get('album'), 'small_text':'FollowTheLyrics'},
                    'buttons':[{'label':'Links','url':'https://linktr.ee/FollowTheLyrics'}]}
            tick = int(max(0,time.monotonic()-_epoch)/interval(draft))
            rendered = render(base, track, draft, lyric, known and not lyric, tick)
        field = 'details' if rendered.get('status_display_type') == 2 else 'state'
        status.setText('Listening to ' + str(rendered.get(field) or 'FollowTheLyrics'))
        assets = rendered.get('assets', {})
        buttons_text = ' | '.join(b['label'] for b in rendered.get('buttons', []))
        detail.setText(('Sample preview' if sample else 'Current track preview') + (' | Add-on attached' if active else ' | Waiting for Discord Rich Presence') + '\n' + str(rendered.get('details') or '') + '\n' + str(rendered.get('state') or '') + '\nArtwork: ' + str(assets.get('large_text') or 'Default') + ' | ' + str(assets.get('small_text') or 'Default') + '\nButtons: ' + (buttons_text or 'None'))
    timer = QTimer(preview); timer.timeout.connect(update_preview); timer.start(1000); update_preview()
    return cards
