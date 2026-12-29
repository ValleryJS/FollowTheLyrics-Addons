# OBS Integration for FollowTheLyrics
![OBS Integration thumbnail](thumbnail.png)

**Version 1.4.0 • FollowTheLyrics 2.2.0–2.3.1 • API v1**

Display synchronized lyrics in OBS Studio without having to display or capture
FollowTheLyrics' desktop overlay. The add-on runs entirely on the same computer.

## Setup

1. Install the ZIP from FollowTheLyrics' Add-ons page and enable it.
2. Open the **OBS** tab, choose your independent display mode and output, then click **Copy URL**.
3. In OBS, add a **Browser** source. Leave **Local file** unchecked and paste the URL.
4. Match the width, height and custom FPS in OBS to the selected output (1920 × 1080 at 60 FPS by default).
5. Keep the Browser source above your gameplay source.
6. Click **Hide desktop lyrics** on the OBS tab (or use FTL's existing tray menu).
   This uses FTL's native visibility control, not a second overlay.

Keep FTL running and play a track. The source is intentionally transparent and
blank until lyrics or an enabled native track card are available. If you change the add-on's port, update the URL
in OBS. You can paste the same URL into multiple OBS scenes. The token is private:
do not post it in screenshots or stream setup guides.

## Settings

The **OBS** tab uses FTL's own animated mode/template cards, colour previews,
segmented selectors, toggle switches, text-size slider and searchable font list.
It saves a separate display profile. On first launch the
current desktop appearance is copied once; future desktop setting changes do
not affect OBS. Use **Copy current FTL appearance** if you want to copy it again.

- Classic, Typewriter, Edit, or Legacy browser mode.
- Column placement, word animation, colour, font and text scale.
- Edit templates (FTL 2.3.0+): **Original**, **Block** (native animated word
  blocks, moving camera and slices), and **Paper cutout** (native torn-paper
  and handwriting effect).
- Each new Edit template has an independent text size (30–160%); the original
  size range remains 70–160%. Existing profiles migrate their shared size.
- Left, center or right template placement for Block and Paper cutout, using
  the full selected OBS canvas. Block has its own optional album colours.
- Independent 3D side perspective (Original and Block) and stacked words
  (Original only). Original's native 3D effect tilts left/right placements,
  not centred lines; toggling it does not move the current line.
- Existing OBS profiles keep the Original template. Copy current FTL appearance
  also copies the new template, its position and Block album colour preference.
  On FTL 2.2.0, new templates are disabled and Original is used instead.
- Beat pulse, word particles, translations, track card and title flash.
- Dedicated output canvas: 720p, 1080p, 1440p or vertical 1080 × 1920.
- 60 FPS target by default; 30 FPS for lower CPU load.
- Additional OBS sync offset (+ earlier), on top of FTL's playback offset.

The profile is persisted in the add-on data directory and survives restart.
For the old HTML look, select **Legacy browser**; the legacy appearance controls
in **General → OBS Integration** then apply. The local port is also configured
there (default 17854). If another process occupies it, change the port and copy
the updated URL.

No OBS WebSocket plugin, remote hosting, internet service, or external Python
dependencies are required. The server binds to 127.0.0.1 only and provides only
fixed static assets and the current lyric frame (JSON or transparent PNG). It rejects foreign Host headers,
uses a persistent random URL token, and does not expose a directory or full
lyric history. It stops when the add-on is disabled.

## Compatibility

Supports the upstream FollowTheLyrics 2.2.0, 2.3.0 and 2.3.1 native renderers, including the latter's independent Edit template sizes. The add-on reads the existing FTL overlay's clock and lyric model on the Qt
GUI thread, independent of the desktop overlay's visibility. This read-only
adapter uses private core attributes because the public API v1 does not expose
word timing or continuous playback position. It never patches the core. On an
unsupported host it falls back to the public track/lyric events: line timing
only, no guaranteed small-seek corrections, and playback may need to change
tracks after enabling the add-on.

Native mode paints the FTL draw routines directly onto an independent
transparent raster, rather than a hidden desktop widget. The output is not
affected by desktop DPI, monitor exclusions, other add-ons' HUD/style hooks or
game suppression. Original Edit placements remain randomized; Block and Paper cutout use FTL's native template placement and rendering. Native PNG frames are
cropped to their actual alpha bounds, transmitted only when fresh, inside a versioned frame envelope carrying their
original canvas dimensions and absolute position. Older or cached browser clients
receive full-size transparent PNGs so crops cannot be enlarged or centred.
Refresh the OBS source after updating to use the optimized transport. The encoder has a bounded queue and the browser
waits for new frames instead of sleeping between requests. 60 FPS is a target,
not a guarantee; actual throughput depends on effects, output size and hardware.
Native rendering runs only while a browser source is connected. Unsupported
native renderers fall back to the legacy appearance. The source receives no audio.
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
