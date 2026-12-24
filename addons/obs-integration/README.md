# OBS Integration for FollowTheLyrics
![OBS Integration thumbnail](thumbnail.png)

**Version 1.1.0 • FollowTheLyrics 2.2.0 • API v1**

Display synchronized lyrics in OBS Studio without having to display or capture
FollowTheLyrics' desktop overlay. The add-on runs entirely on the same computer.

## Setup

1. Install the ZIP from FollowTheLyrics' Add-ons page and enable it.
2. Open the **OBS** tab, then click **Copy URL**.
3. In OBS, add a **Browser** source. Leave **Local file** unchecked and paste the URL.
4. Set width and height to match your scene canvas, for example 1920 × 1080.
5. Keep the Browser source above your gameplay source.
6. Click **Hide desktop lyrics** on the OBS tab (or use FTL's existing tray menu).
   This uses FTL's native visibility control, not a second overlay.

Keep FTL running and play a track. The source is intentionally transparent and
blank until lyrics are available. If you change the add-on's port, update the URL
in OBS. You can paste the same URL into multiple OBS scenes. The token is private:
do not post it in screenshots or stream setup guides.

## Settings

By default OBS follows FTL's **Display** and native style settings in real time.
Classic, Typewriter and Edit use the actual FTL Qt renderer, including position,
font, scale, colour, animation, timing, translations and title card preferences.
The renderer is off-screen and does not inherit desktop visibility or game
suppression. In Edit mode, independently randomized placements can differ from
the desktop. The source preserves the selected FTL screen's aspect ratio and
fits it within the OBS canvas; use matching aspect ratios for best results.

Open **General → OBS Integration** for the additional sync offset and port.
Turn off **Follow FTL Display and Style** to restore the custom browser
appearance. The settings prefixed Custom then control:

- Font family, size, base and sung-text colours, optional FTL album colour.
- Real word-level highlighting for lyrics that have character timing. Otherwise,
  show the entire current line without fabricated word timing.
- Optional upcoming line and text shadow.
- Top, center or bottom placement, left/center/right alignment, padding.
- Hide lyrics while paused or during long instrumental gaps.


The local port defaults to 17854. Another process using this port requires a
different port; use the OBS tab’s Retry button if necessary. Positive OBS offsets
show lyrics earlier. Native mode follows FTL’s pause/gap behaviour.

No OBS WebSocket plugin, remote hosting, internet service, or external Python
dependencies are required. The server binds to 127.0.0.1 only and provides only
fixed static assets and the current lyric frame (JSON or transparent PNG). It rejects foreign Host headers,
uses a persistent random URL token, and does not expose a directory or full
lyric history. It stops when the add-on is disabled.

## Compatibility

Inspected against upstream FollowTheLyrics 2.2.0 and ValleryJS's 2.2.0 development
fork. The add-on reads the existing FTL overlay's clock and lyric model on the Qt
GUI thread, independent of the desktop overlay's visibility. This read-only
adapter uses private core attributes because the public API v1 does not expose
word timing or continuous playback position. It never patches the core. On an
unsupported host it falls back to the public track/lyric events: line timing
only, no guaranteed small-seek corrections, and playback may need to change
tracks after enabling the add-on.

Native mode renders with FTL’s bundled Qt renderer, not desktop capture.
Rendering is active only while a browser source is polling, up to 25 fps; frames
are capped at 2560 × 1440 to limit CPU and memory use. Unsupported native
renderers fall back to the custom browser appearance. Third-party effects are
not guaranteed across all add-on combinations. The source receives no audio.
The original FTL timing offset applies in addition to the OBS offset when the
core clock is available. The OBS tab's desktop-visibility button uses the
standard FTL controller where available; the tray menu is always an alternative.

## Testing

From the repository root (the Qt and Chromium smoke tests require their optional test dependencies):

```sh
python -m unittest discover -s tests -p 'test_obs_*.py' -v
python tools/package_addon.py obs-integration
```

Manual acceptance: install/enable the package in the actual FTL build, add its
URL to OBS, play a song with timed lyrics, hide the desktop overlay, seek forward
and back, pause, switch tracks, disable and re-enable the addon. Confirm source
transparency, reconnect, styling and sync in a real OBS Browser Source.
