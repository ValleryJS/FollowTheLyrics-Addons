# Cat's Edition Theme — Midnight Violet

![Cat's Edition Theme by ValleryJS](thumbnail.png)

[Thumbnail SVG source](thumbnail.svg).

An optional theme for FollowTheLyrics that lets users decide which parts of the interface to customise.

## Appearance switches

Cat's Edition exposes independent switches in the application's **General** settings:

- **Custom navigation sidebar**: replace the native top navigation.
- **Cat's Edition header**: show or hide the additional branded header.
- **Now Playing and lyrics headings**: add section captions.
- **Track and album card**: style the active song panel and album artwork container.
- **Lyrics card**: style the lyrics container.
- **Quick settings card**: customise the quick settings panel.
- **Custom typography and text colours**: apply the theme's text treatment.
- **Inputs and buttons**: customise standard interactive controls.
- **Purple accent colour**: override the standard highlight colour.
- **Midnight Violet background and glow**: change the panel's background colours.

Each section starts enabled, but can be switched off individually without disabling the whole add-on. Settings are persisted and should apply immediately.

## Compatibility

**Requires FollowTheLyrics's generic `theme_sections` and `theme_qss_parts` API.** Earlier builds cannot apply these independent controls.

Package with `python tools/package_addon.py cats-edition`, then install the generated ZIP through the application's Add-ons page.

The theme provides appearance only. Playback controls belong to War3l's separate media control add-on. The default UI and unrelated add-ons continue to work when theme sections are disabled.
