# Multi-Monitor 1.1

![Multi-Monitor by ValleryJS](thumbnail.png)

Artwork: [SVG source](thumbnail.svg).

Visual screen selection for FollowTheLyrics.

## How to use

1. Install the add-on ZIP from **Add-ons → Install a ZIP** and enable it.
2. Open **Display → Placement and Size → Screen**.
3. Click the monitors in the visual layout to choose which displays receive lyrics.
4. Use **All displays** to select all connected screens.

The diagram uses the connected screens' actual desktop geometry, so displays appear in their relative positions. One screen stays selected at minimum. Choices are saved using the native screen identifiers so they survive changes in monitor enumeration order. If a selected monitor is unplugged, FollowTheLyrics falls back to native single-screen behaviour.

Disabling the add-on restores War3l's original screen picker.

## Compatibility

**Requires the visual screen-picker API extension:** the generic `screen_picker_widget(screens, selected, on_select)` callback supported by the [corresponding core PR](https://github.com/ValleryJS/FollowTheLyrics-dev/pulls). Earlier extended API builds still support the v1.0 screen-choice presets, but cannot display the visual picker.

Multi-Monitor uses three API hooks:

- `screen_picker_widget(screens, selected, on_select)` to return a custom QWidget
- `on_screen_choices(choices, screens)` for the older built-in preset selector
- `on_screen_layout(screens, selection)` for the actual combined overlay geometry

No custom navigation tab or core-specific Multi-Monitor code is required.

## Notes

- Qt reports logical desktop coordinates. Multi-DPI scaling and window-manager behaviour should be tested on real hardware.
- The core does not yet clip individual lyric lines to separate monitor rectangles. Overly wide lyrics may still cross display boundaries, which needs a separate rendering fix.
- If monitors are disconnected, the visual picker validates saved selections before applying them.
- To package: `python tools/package_addon.py multi-monitor`.

The ZIP contains `manifest.json` and `addon.py` at its root.
