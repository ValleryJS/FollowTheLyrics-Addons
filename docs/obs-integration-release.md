# OBS Integration 1.0.0 release

## Release checklist

- [x] Manifest and API v1 compatibility reviewed against FTL 2.2.0.
- [x] Original catalogue thumbnail (1280 × 640 PNG).
- [x] Setup, settings, privacy, troubleshooting and compatibility documented.
- [x] Automated timing, HTTP, stale-data and package validation tests.
- [ ] Review the cross-platform Qt and Chromium CI checks.
- [ ] Smoke-test in the actual FTL 2.2.0 app and OBS Studio on Windows.
- [ ] Tag the tested source, verify the release asset and its checksum.
- [ ] Submit to the upstream catalogue.

Do not submit an unverified download URL. Run the existing release workflow by
creating the tag `obs-integration-v1.0.0` on the tested commit. The official
ZIP must be the generated release asset, not the repository's source archive.
The upstream catalogue records the SHA-256 of that exact asset.

## Catalogue submission

| Field | Value |
| --- | --- |
| Add-on ID | `obs-integration` |
| Name | OBS Integration |
| Version | `1.0.0` |
| Type | ftl (Python add-on that runs inside FollowTheLyrics) |
| Description | Display synchronized FollowTheLyrics lyrics in OBS Studio without showing them on your gameplay screen. |
| ZIP (expected once published) | https://github.com/ValleryJS/FollowTheLyrics-Addons/releases/download/obs-integration-v1.0.0/obs-integration-1.0.0.zip |
| Homepage | https://github.com/ValleryJS/FollowTheLyrics-Addons/tree/main/addons/obs-integration |
| Image | https://raw.githubusercontent.com/ValleryJS/FollowTheLyrics-Addons/main/addons/obs-integration/thumbnail.png |
| Tags | obs, streaming, lyrics, browser-source, overlay, karaoke |

Install notes: Requires FollowTheLyrics 2.2.0 and OBS Studio. Install and enable
the ZIP, open the OBS tab, copy the URL into an OBS Browser source and set its
dimensions to your canvas. Hide the FTL desktop lyrics if desired. Configure
appearance and sync under General > OBS Integration. No OBS WebSocket plugin
is needed.

## Release notes

First release of OBS Integration for FollowTheLyrics.

- Dedicated OBS tab with browser-source URL and preview.
- Transparent, local-only browser source independent of the desktop overlay.
- Real-time line sync; word highlighting when genuine word timing is available.
- Configurable font, colours, alignment, position, shadow and timing offset.
- Optional upcoming line and automatic clearing on pause, missing lyrics,
  instrumental gaps and disconnect.
- Persistent private source URL, no additional external services or dependencies.

Targets FTL 2.2.0. Browser source styling is separate from the desktop renderer.
