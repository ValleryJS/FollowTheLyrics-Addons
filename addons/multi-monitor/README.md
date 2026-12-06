# Multi-Monitor

Adds multi-display spanning options to **Display → Placement and Size → Screen** in FollowTheLyrics.

## How to use

1. Install the ZIP from **Add-ons → Install a ZIP** and enable Multi-Monitor.
2. Open **Display**, then find the existing **Screen** selector.
3. Choose **Span all** to cover your entire desktop, or an adjacent **Span display + display** preset.
4. To return to a single screen, use any native display option.

The add-on does not create its own tab or settings panel. It uses the official `on_screen_choices` and `on_screen_layout` hooks.

### Behaviour

- Pair presets follow the screens' virtual-desktop positions, not the order Qt enumerates them.
- Display choices have stable IDs derived from native screen names/serials. They survive enumeration reordering as long as those identifiers remain consistent.
- For two monitors, **Span all** is the same as the only possible pair.
- When a chosen pair is disconnected, the hook returns `None` to let FollowTheLyrics use its native single-display fallback.
- The combined geometry retains the physical monitor arrangement. It does **not** stitch individual windows into an artificial contiguous row or crop gaps between monitors.
- No changes to the native screen picker or core UI are needed.

### Compatibility

Requires a FollowTheLyrics build with both `on_screen_choices(choices, screens)` and `on_screen_layout(screens, selection)` support. Earlier builds will not show the new choices.

### Limitations

This is a **single Qt overlay window across a virtual desktop**. Windows multi-DPI scaling, maximized-window behaviour, monitors with gaps, and overlays across different GPUs can behave differently depending on Qt and the window manager. Test with your physical display configuration before catalogue publication.

The current core accepts per-screen rectangles but does not yet clip lyric drawing to them. If a lyric line is too wide, it can still cross a monitor boundary. This requires a separate upstream rendering change and is not solved simply by returning the areas list.

## Build

From the repository root:

```bash
python tools/package_addon.py multi-monitor
```

This creates `dist/multi-monitor-1.0.0.zip` with `manifest.json` and `addon.py` at the archive root.
