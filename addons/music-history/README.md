# Music History

A dedicated **History** tab for FollowTheLyrics. Tracks are stored in a local JSON file. Nothing is sent to an external service.

## Features

- Searchable listening history with Today (local calendar day), 7 days, 30 days, and All time filters
- Overview of listening time, unique artists, recorded sessions, and qualified plays
- Most-played songs and artists, calculated from sessions with at least 15 seconds of playback
- Tracking opt-in, configurable history retention, and Clear history with confirmation
- Playback time accumulation while playing, excluding paused time and capping long system-sleep gaps
- Native add-on tab using the existing UI API, no core edits

## Install

Download `music-history-1.1.0.zip` from the [Music History release](https://github.com/ValleryJS/FollowTheLyrics-Addons/releases/tag/music-history-v1.1.0), or build a ZIP with `python tools/package_addon.py music-history` or zip `manifest.json` and `addon.py` at the archive root. Install it through **Add-ons → Install a ZIP** and enable it.

Open **History** and switch on **Record listening history**. Tracking is **off by default**. The first entry is recorded when the core next emits a playing track event; the add-on does not backfill music played before installation.

## Data and privacy

The file is stored at `api.data_dir / "history.json"`. Writes are atomic and use only Python standard-library modules available in the packaged application. Clearing history deletes recorded sessions, and disabling tracking stops further recording. Retention pruning happens at startup and periodically. Records are only created when playback is reported as playing.

A **play** is counted after 15 seconds of listening. Short skips still appear in the history list, but do not count toward most-played rankings. Playtime is measured using monotonic clock intervals and saved regularly. Missing or delayed player events and computer sleep can make playtime an estimate rather than an exact audio sample count.

No account, network access or external service is required. The add-on does not capture audio or save lyric contents. Removing the add-on may leave local data until the user deletes its data directory.

## Storage compatibility

Music History 1.1 uses JSON because the packaged FollowTheLyrics Python runtime does not include `sqlite3`. It needs no database module or third-party dependency. The earlier 1.0 `history.sqlite3` file is not read or modified by this release. If the earlier release created one, keep it as a backup; the new history starts independently in `history.json`.
