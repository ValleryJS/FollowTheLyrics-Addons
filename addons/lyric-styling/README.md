# Lyric Styling 2.0

![Lyric Styling by ValleryJS](thumbnail.png)

Adds an optional **Custom colour** card directly beside the native **Album colours** and **Luminous white** choices in **Style → Text colours**.

Select the custom colour card to use a chosen lyric colour. Use **Choose custom colour** beneath the three choices to open the system colour picker. Switching back to Album or White turns the custom-colour override off.

The optional **Disable lyric glow**, **Enable text depth**, and **Text depth (1–8 px)** settings appear directly in the existing **Style → Animation** card, without a new tab or separate add-on settings card.

The implementation uses only the add-on's declared settings and the public `on_text_style` and `on_text_effects` callbacks.

**Requires the compatible generic inline settings API** with `placement: "style.colors"`, `placement: "style.animation"`, and `active_setting` support. On older builds the add-on will not inject its native colour card; use a compatible FollowTheLyrics version.

Build with `python tools/package_addon.py lyric-styling`.
