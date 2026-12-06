# Releasing add-ons

Every add-on has its own source directory under `addons/`, including a valid `manifest.json` and Python entrypoint. Run `python tools/package_addon.py <folder>` to generate an installable ZIP.

To publish a specific version, update `manifest.json` first and create a GitHub tag `<folder>-v<manifest.version>`. GitHub Actions will validate and package that folder, then attach the ZIP to the tag's release. Do not modify the bytes of a published ZIP, since the upstream catalogue pins its SHA-256 checksum.

For pre-release testing, use the manual workflow run with the add-on folder name; this creates a downloadable Actions artifact without a public GitHub Release.

Submit the immutable release asset through [War3l's submission form](https://github.com/War3l/FollowTheLyrics-Addons/issues/new?template=submit-addon.yml). Check minimum FTL core compatibility first.
