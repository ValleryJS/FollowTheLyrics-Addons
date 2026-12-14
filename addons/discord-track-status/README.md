# Discord Rich Presence Extended (RPC+)

Version 0.3.0 by ValleryJS. Requires FollowTheLyrics with the native add-on settings and custom tab APIs, and Discord Rich Presence 1.1.5. Install the ZIP over Discord Track Status (same ID), enable both add-ons and open RPC+.

## Settings

- Member status accepts `{artist}`, `{title}`, `{album}`, `{platform}` and `{lyric}`. Lyrics are opt-in. Rotation formats are separated by `|`.
- Experimental live lyrics take priority over rotation when a lyric is active. The instrumental message is used only when timed lyrics exist and there is a gap. Missing lyrics fall back to the configured status. Scrolling can be combined with either mode.
- Update interval: 5–120 seconds. War3l's original worker handles the actual Discord transmission; network latency, client rate limiting and scheduling may affect timing.
- Custom buttons replace the original button when enabled. The Find song button uses a direct URL when metadata supplies one, otherwise a Spotify or YouTube search. Maximum two buttons, HTTPS only. Clickable song and artist text are experimental; artist text is clickable only when the state field contains the artist.
- Custom logo replaces the small FTL logo and large fallback logo, retaining available album art. Hover text supports placeholders; custom small hover overrides the platform indicator.
- Presets and preview are available in the RPC+ tab; save settings to apply. Presets are stored locally. Applying the live lyrics preset enables sharing lyric text with Discord. The preview is a local approximation, not the Discord client.

The extension uses runtime patching of the original activity builder and update interval. It does not create its own IPC connection. Disabling restores the original builder and interval. The extension monitors dependency reloads. Future upstream changes may require compatibility updates. Restart or change tracks if enabling during a song for which lyric events have already been emitted.

Tested with simulated activity payloads and lifecycle tests, not a live Discord session or packaged Qt runtime.
