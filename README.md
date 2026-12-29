# ValleryJS FollowTheLyrics Add-ons

Independent add-ons for [FollowTheLyrics](https://github.com/War3l/FollowTheLyrics).

## Available source

| Add-on | Folder | Status |
| --- | --- | --- |
| **OBS Integration** | [`addons/obs-integration/`](addons/obs-integration/) | v1.3.0, complete source; native Original, Block and Paper cutout Edit templates and positioned low-latency OBS output |
| **Music History** | [`addons/music-history/`](addons/music-history/) | v1.1.1, complete source; private local listening history |
| **FTL RGB Sync** | [`addons/ftl-rgb-sync/`](addons/ftl-rgb-sync/) | v0.3.0, complete source; GALLEON Direct hardware-tested, experimental |
| **Discord Rich Presence Extended (RPC+)** | [`addons/discord-track-status/`](addons/discord-track-status/) | v0.3.0, complete source; requires Discord Rich Presence 1.1.5 |
| **Vice City Theme** | [`addons/vice-city/`](addons/vice-city/) | v1.1.0, complete source |
| **Cat's Edition Theme** | [`addons/cats-edition/`](addons/cats-edition/) | v1.5.0, complete source |
| **Multi-Monitor** | [`addons/multi-monitor/`](addons/multi-monitor/) | Final source ZIP needed |
| **Lyric Styling** | [`addons/lyric-styling/`](addons/lyric-styling/) | Final source ZIP needed |

Only complete source is included. This repository does **not** substitute a screenshot or a placeholder for functional add-on code.

## Packaging and releases

Each add-on is a separate, installable ZIP with `manifest.json` and `addon.py` at the ZIP root. A tagged release (such as `cats-edition-v1.5.0`) packages only that add-on. The GitHub Actions workflow validates the manifest version against the tag and publishes a release ZIP and SHA-256 checksum. The workflow supports other addons automatically when their full source is added to `addons/<name>/`.

Release tags follow `<folder>-v<version>`, for example `cats-edition-v1.5.0`. Each add-on has its own independent version.

For a local test, see [`docs/releasing.md`](docs/releasing.md).

## Upstream catalogue

Submit the **GitHub Release asset URL** to [War3l's submission form](https://github.com/War3l/FollowTheLyrics-Addons/issues/new?template=submit-addon.yml). Do not point the catalogue at a source archive: it must link to the generated ZIP.

Cat's Edition 1.5.0 uses the newer optional theme API (`theme_ui`, `theme_layout`, `theme_qss`) in the development fork. It should not be published to users of an older upstream build until those hooks have landed upstream.

Author: [@ValleryJS](https://github.com/ValleryJS).
