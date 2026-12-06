# Make a FollowTheLyrics add-on

A FollowTheLyrics add-on is a ZIP package. Add-ons can react to music playback, display controls and tabs, customise lyrics and overlays, adjust monitor layouts, or change the application's appearance.

Start with the basic example below, then use the sections that apply to your add-on.

> **Version support:** The basic playback callbacks work with the original add-on API. Advanced features, including rendering hooks, custom tabs, and optional theme sections, require a build that includes those extensions. The manifest still uses `"api_version": 1`; this value alone does **not** guarantee that every extension is supported. Check the application version before publishing or installing advanced add-ons.

## Choose an add-on type

| Type | What it does | ZIP contents |
| --- | --- | --- |
| `ftl` | Python add-on loaded by FollowTheLyrics | `manifest.json`, Python entry point and any assets |
| `game` | Installs files for a supported game integration | `manifest.json` and a `game/` directory |
| `external` | Catalogue-only package downloaded with external installation instructions | Described by the catalogue; it is **not** an executable `AddonManager` type |

Built-in game integrations are defined by the application. For example, `cyberpunk-2077` is a supported integration ID. Do not assume arbitrary game IDs are accepted.

## Create a Python add-on

Keep `manifest.json` and the entry file at the **root of the ZIP**, not inside an extra directory.

```text
hello-addon.zip
├── manifest.json
└── addon.py
```

**manifest.json**

```json
{
  "id": "hello-addon",
  "name": "Hello Add-on",
  "version": "1.0.0",
  "type": "ftl",
  "api_version": 1,
  "entry": "addon.py",
  "author": "your-github-login",
  "description": "Logs playback and lyric events."
}
```

**addon.py**

```python
api = None


def on_enable(app_api):
    global api
    api = app_api
    api.log("Enabled")


def on_track(track):
    if track is None:
        return
    api.log(f"{track.get('artist', '')} - {track.get('title', '')}")


def on_lyrics(key, lines):
    api.log(f"Received {len(lines)} lyric lines")


def on_disable():
    if api is not None:
        api.log("Disabled")
```

All callbacks are optional. Implement only those your add-on needs.

### Lifecycle and playback callbacks

| Callback | Called when | Arguments |
| --- | --- | --- |
| `on_enable(api)` | An enabled Python add-on loads | An `AddonAPI` instance |
| `on_disable()` | Add-on unloads or is disabled | None |
| `on_track(track)` | Track or playback state changes | Track dictionary, or `None` |
| `on_lyrics(key, lines)` | Lyrics are delivered | Track key and lyric dictionaries |
| `on_settings_changed(settings)` | Manifest settings are saved | **Full** current settings dictionary |

Track dictionaries may include `title`, `artist`, `album`, `duration`, `position`, `playing`, `app`, and `key`. Lyric dictionaries commonly contain `time`, `text`, and `end`, in seconds. Use `.get()` where appropriate.

The `api` argument currently exposes:

| Member | Purpose |
| --- | --- |
| `api.addon_id` | Installed add-on ID |
| `api.app_version` | Running application version |
| `api.data_dir` | Persistent per-add-on data directory (`pathlib.Path`) |
| `api.log(message)` | Write to the application log |
| `api.get_settings()` | Return saved manifest settings with defaults |
| `api.get_setting(key, default=None)` | Read one manifest setting |
| `api.player` | Current player interface, if available; may be `None` |

`api.player` is useful for playback integrations, but availability and supported operations depend on the active player. Do not treat it as an unrestricted or version-independent public API.

Keep event handlers fast. Use a worker thread for blocking operations and arrange clean shutdown in `on_disable()`. Qt widgets must be created or modified on the GUI thread.

## Add settings

The app generates controls from `settings` in your manifest. Supported types are `boolean`, `text`, and `color`. Settings persist across restarts.

```json
{
  "id": "lyric-options",
  "name": "Lyric Options",
  "version": "1.0.0",
  "type": "ftl",
  "api_version": 1,
  "entry": "addon.py",
  "settings": [
    {
      "key": "enable_glow",
      "type": "boolean",
      "label": "Enable glow",
      "default": true,
      "page": "style"
    },
    {
      "key": "lyric_color",
      "type": "color",
      "label": "Lyric colour",
      "default": "#CCAAFF",
      "page": "style"
    },
    {
      "key": "profile_name",
      "type": "text",
      "label": "Profile name",
      "default": "",
      "page": "general"
    }
  ]
}
```

**Example entry file**

```python
api = None


def on_enable(app_api):
    global api
    api = app_api
    update_settings(api.get_settings())


def on_settings_changed(settings):
    update_settings(settings)


def update_settings(settings):
    if api is not None:
        api.log(f"Glow enabled: {settings['enable_glow']}")
```

Supported `page` values: `display`, `style`, `music`, `games`, and `general`. Omit `page` if you do not need a specific settings page. The extended add-on manager accepts up to **30** settings; keys must match `[a-z][a-z0-9_]{0,63}`. Boolean values must be actual JSON booleans. Colour defaults must use `#RRGGBB`; other string settings may be up to 2,048 characters. Setting labels may be translated using language-keyed dictionaries.

Use the built-in settings system for ordinary switches and colour choices. Only build custom widgets when the generated controls cannot express the interaction.

## Add widgets to the Home page

Implement `home_widget(ui)`. Return a PyQt6 widget or `None`. The app calls it when building the Home page.

```python
from PyQt6.QtWidgets import QLabel

def home_widget(ui):
    return QLabel("Hello from my add-on")
```

The UI context exposes helpers used by bundled add-ons, including `ui.Card`, `ui.lang` and (when available) `ui.player`. These are application UI hooks, so check compatibility against the version you support. Parent widgets and release timers/resources when the UI is destroyed.

## Add a dedicated tab

A tab needs **both** a `tab` manifest entry and a `tab_widgets(ui)` callback. Return a list of QWidget instances.

**Manifest addition**

```json
{
  "tab": {
    "title": {"en": "Visualizer", "fr": "Visualiseur"},
    "hint": {"en": "A view supplied by the add-on."}
  }
}
```

**Entry file addition**

```python
from PyQt6.QtWidgets import QLabel

def tab_widgets(ui):
    return [QLabel("My visualizer goes here")]
```

Include the `tab` object in your **existing** manifest; do not make a second manifest file. For translated strings, the app selects the active language, then `en`, then another provided translation. The tab title limit is 32 characters and the hint limit is 160.

## Lyric processing and drawing hooks

The extended API supplies several optional hooks. They serve different purposes:

| Callback | Intended use | Return |
| --- | --- | --- |
| `on_prepare_lyrics(lines)` | Change lyric line data before use | Changes are made to the supplied list |
| `on_text_style(brush, glow)` | Adjust lyric brush and glow strength | `(QBrush, float)`, or `None` to leave unchanged |
| `on_text_effects(painter, path)` | Draw additional effects using a lyric `QPainterPath` | None |
| `on_hud_active(context)` | Tell the app whether the add-on's HUD is active | Truthy/falsey |
| `on_render_hud(painter, context)` | Render a HUD overlay | None |

**Example: change lyric text colour and disable glow**

```python
from PyQt6.QtGui import QBrush, QColor

def on_text_style(brush, glow):
    return QBrush(QColor("#CCAAFF")), 0.0
```

The style callback must return a `QBrush` and a numeric glow strength between **0 and 20**. In the draw callbacks, the manager saves and restores the painter state. Keep drawing operations short, and do not call widget APIs from unrelated threads.

**Important:** The extended add-on manager disables an add-on after a failure in the rendering hooks (including text style, HUD, and text effects). Treat exceptions inside drawing code as bugs to fix, not as routine flow control. Other non-render event failures are logged separately.

## Screen selection and multi-monitor layouts

Two further extension points are available:

| Callback | Purpose |
| --- | --- |
| `on_screen_choices(choices, screens)` | Add or modify entries in the screen-selection choices dictionary |
| `on_screen_layout(screens, selection)` | Provide custom monitor geometry for a selected layout |

`on_screen_choices` changes the supplied `choices` dictionary in place. `on_screen_layout` may return `None` for the default behaviour, or a `(bounds, areas)` tuple. The manager validates that `bounds` is a nonempty `PyQt6.QtCore.QRect`, and that `areas` is a list with exactly one entry per screen.

The shape and meaning of `areas` and the selection IDs depend on the overlay implementation. Read the current screen/overlay code before implementing a complex layout; do not assume these callbacks establish a general desktop-window management API.

## Build a theme

Themes are normal `ftl` add-ons. The generic theme API supports:

| Manifest field | Behaviour |
| --- | --- |
| `theme_qss` | Single optional QSS filename, placed at ZIP root |
| `theme_accent` | Optional `#RRGGBB` accent |
| `theme_layout` | `default` or `sidebar` |
| `theme_ui` | Labels plus optional background and aura colours |
| `theme_icon` | Optional PNG filename, used by supported theme startup UI |
| `theme_sections` | Map UI feature names to boolean setting keys |
| `theme_qss_parts` | Map UI feature names to individual root-level QSS files |

The per-section fields require a **compatible build with the extended theme API**. They let a user keep the original interface while opting into only selected theme features.

### Theme with independent switches

```text
optional-theme.zip
├── manifest.json
├── addon.py
├── sidebar.qss
├── lyrics.qss
└── controls.qss
```

```json
{
  "id": "optional-theme",
  "name": "Optional Theme",
  "version": "1.0.0",
  "type": "ftl",
  "api_version": 1,
  "entry": "addon.py",
  "theme_layout": "sidebar",
  "theme_accent": "#AA77FF",
  "theme_ui": {
    "brand": "FollowTheLyrics",
    "subtitle": "CUSTOM EDITION",
    "header": "My Theme",
    "footer": "Custom UI",
    "home_label": "Now Playing",
    "settings_label": "Settings",
    "now_playing_label": "NOW PLAYING",
    "lyrics_label": "LIVE LYRICS",
    "background": "#12101B",
    "aura": ["#573080", "#31204F", "#492861"]
  },
  "settings": [
    {"key": "skin_sidebar", "label": "Custom sidebar", "type": "boolean", "default": true, "page": "general"},
    {"key": "skin_lyrics", "label": "Lyrics panel", "type": "boolean", "default": true, "page": "general"},
    {"key": "skin_controls", "label": "Buttons and controls", "type": "boolean", "default": true, "page": "general"},
    {"key": "skin_accent", "label": "Purple accent", "type": "boolean", "default": true, "page": "general"},
    {"key": "skin_background", "label": "Background effects", "type": "boolean", "default": true, "page": "general"}
  ],
  "theme_sections": {
    "sidebar": "skin_sidebar",
    "lyrics": "skin_lyrics",
    "controls": "skin_controls",
    "accent": "skin_accent",
    "background": "skin_background"
  },
  "theme_qss_parts": {
    "sidebar": "sidebar.qss",
    "lyrics": "lyrics.qss",
    "controls": "controls.qss"
  }
}
```

**addon.py**, for a manifest-only theme:

```python
def on_enable(api):
    api.log("Optional Theme enabled")
```

The QSS files are regular Qt stylesheets. Each file should target its own UI components rather than applying a global rule to every widget. For example, `lyrics.qss` could contain:

```css
QFrame#ThemeLyricsFrame {
    background: #1D1429;
    border: 1px solid #55426B;
    border-radius: 16px;
}
```

Supported feature names are `sidebar`, `header`, `labels`, `track`, `lyrics`, `quick_settings`, `typography`, `controls`, `accent`, and `background`. A `theme_sections` value must refer to an existing **boolean** setting key. A `theme_qss_parts` value must be a simple `.qss` filename such as `lyrics.qss`, not a path. Unmapped parts remain enabled; map every part that users should be able to disable.

`theme_ui` accepts only the eight label fields in the example, `background` (`#RRGGBB`), and `aura` (exactly three `#RRGGBB` strings). Label values must be strings of at most 160 characters. Background and aura apply through the generic panel painter when the background feature is on.

**Compatibility note:** older builds understand at most a subset of theme fields. With the extended theme API, a theme can use section QSS instead of a monolithic `theme_qss`. Users should be told which FollowTheLyrics version or commit is required. Do not replace an existing user's whole UI by default unless that is the declared behaviour of the theme.

## Manifest reference

| Field | Required | Notes |
| --- | --- | --- |
| `id` | Yes | Lowercase letters, digits, `_` or `-`; 2–64 characters, starts with a letter or digit; must stay stable |
| `name` | Yes | Non-empty string |
| `version` | Yes | String; use numeric dotted versions for releases |
| `api_version` | Yes | Currently `1` |
| `type` | Recommended | `ftl` (default) or `game` |
| `entry` | For `ftl` | Root-level filename matching `[a-zA-Z0-9_-]+.py` |
| `integration` | For `game` | Must match a built-in supported integration ID |
| `author` | Recommended | GitHub login |
| `description` | Recommended | Plain-language purpose |
| `settings` | No | Up to 30 `text`, `boolean` or `color` controls |
| `tab` | No | Localised title and hint; requires `tab_widgets` |
| `theme_*` | No | Theme-only metadata, see section 8 |
| `listing` | No | Catalogue/display metadata used by bundled add-ons; do not confuse it with runtime API |

A `game` ZIP includes a `game/` folder. An `ftl` ZIP includes the declared Python entry file. File paths in archives may not escape the package root.

### Package limits

The local installer enforces an **80 MiB ZIP** limit, **160 MiB expanded** size limit, and at most **512 archive members**. The theme loader also caps each QSS file it reads at **64 KiB**. Keep package sizes smaller where practical.

The application manager does **not** accept `type: "external"` as an installed runtime manifest; external packages are catalogue entries handled through a separate download workflow.

## Test and publish

1. Build a ZIP with `manifest.json` at its root.
2. Install it through **Add-ons → Install a ZIP** in a compatible build.
3. Enable it and test callbacks, settings persistence, disabling and re-enabling, and app restart.
4. For widgets, test resizing, language switching, and cleanup.
5. For themes, toggle **every** section independently. Ensure disabling all theme sections restores the intended default appearance.
6. For rendering code, test with no track, no lyrics, paused playback, and multiple monitors.
7. Look in the app's data-folder `logs` directory for `api.log` output and exceptions.
8. Publish an immutable versioned ZIP, preferably as a GitHub Release asset.
9. Submit via the [official add-on submission form](https://github.com/War3l/FollowTheLyrics-Addons/issues/new?template=submit-addon.yml).

The catalogue downloader pins a SHA-256 checksum. **Never overwrite an existing published ZIP**; bump its version and create a new asset. Include a clear compatibility requirement for features that exist only in the extended dev API. The catalogue also supports up to eight search tags and a gallery of up to six images.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `ZIP must contain manifest.json at its root` | Remove the extra outer folder in the ZIP |
| Add-on won't install | Verify ID, API version, manifest fields, entry file, and archive paths |
| Settings never appear | Check allowed `type`, `page`, defaults, and unique setting keys |
| Custom tab is missing | Provide both manifest `tab` and `tab_widgets(ui)` |
| Theme only partially applies | Confirm you're using a build with section QSS support and matching setting keys |
| Theme toggles don't affect a component | Ensure its QSS is in the correct mapped section; avoid broad, global QSS rules |
| Add-on disables itself while drawing | Inspect the logged exception from the rendering hook |
| Multi-monitor layout is ignored | Return a nonempty `QRect` and one area per supplied screen |

## Source code and examples

The add-on API is defined by the FollowTheLyrics application code. For details that depend on the app version, check the source of the build you intend to support:

- [FollowTheLyrics source code](https://github.com/War3l/FollowTheLyrics)
- [Official add-on catalogue](https://github.com/War3l/FollowTheLyrics-Addons)
- [Add-on submission form](https://github.com/War3l/FollowTheLyrics-Addons/issues/new?template=submit-addon.yml)

This guide describes both the original add-on system and its expanded capabilities. Features that have not yet been released should only be used with compatible development builds.
