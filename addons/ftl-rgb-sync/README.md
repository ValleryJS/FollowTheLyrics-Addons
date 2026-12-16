# FTL RGB Sync 0.3.0 (experimental)

By ValleryJS. A multi-brand peripheral lighting add-on for FollowTheLyrics. Requires a build with the custom add-on tab and settings APIs. Install the release ZIP via Add-ons, enable it, restart or switch tracks, then open the RGB Sync tab. Hardware output is disabled by default. Choose a backend and device classes, apply settings, then use the five-second lighting test. Test with only one backend first.

![FTL RGB Sync](thumbnail.svg)

## Hardware validation

The author tested v0.3.0 on a physical Corsair GALLEON 100 SD: all nine effects worked, typing remained responsive, and onboard lighting returned when music stopped. Firmware version was not recorded. Forced-exit recovery and USB reconnect have not been tested; keep GALLEON Direct opt-in and experimental. The other backends have simulated tests but no reported physical-device validation. All 30 automated tests passed locally.

## Backends

- **Razer:** Windows with Synapse/Chroma software, Chroma Apps enabled, and the local REST SDK service at `127.0.0.1:54235`. No DLL or Python packages required. Uses standard keyboard, mouse and mousepad effect grids; individual model/zone mapping is handled by Chroma. The connection status indicates API acceptance, not physical hardware detection. If the device does not respond, check Chroma Apps priority and hardware compatibility.
- **Corsair (experimental):** Windows, iCUE 4.31+ running, third-party SDK control enabled. Download the official iCUE SDK **4.x** from https://github.com/CorsairOfficial/cue-sdk/releases, extract it, and select the SDK DLL matching FTL's architecture (normally x64). Keep its companion files beside the DLL. No DLL is distributed here. The add-on uses shared lighting control, not exclusive key or device access. Native ABI and physical hardware need validation on Windows.
- **OpenRGB (experimental):** Start the OpenRGB SDK server on localhost (default port 6742). Requires SDK protocol 3 support. Set the intended keyboards, mice or mousepads to **Direct** mode manually. The add-on does not change or save device modes. It filters these three peripheral classes, and skips recognizable Razer/Corsair devices if the corresponding native backend is enabled to avoid duplicate control. Avoid running two RGB controllers on the same hardware; disable the corresponding native backend if using OpenRGB instead. LED order is used for spatial effects. OpenRGB snapshots LED colours and attempts to restore them on release, unless device IDs change or the connection is lost.
- **Corsair GALLEON Direct (EXPERIMENTAL):** Windows only. No GalleonCore, iCUE, .NET, companion application or extra Python package is required for this backend. Close GalleonCore (including its daemon), Corsair Web Hub and other controllers of the GALLEON before enabling. Start with only GALLEON Direct enabled, keyboard selected, 10 FPS, low brightness and Album Sync. The initial five-second test includes a three-second passive listening period. The backend validates USB VID/PID 1b1c:2b0c, MI_01, usage page FF42/usage 1, and 129-byte report lengths. The published protocol was measured on firmware 2.3.88; the add-on does not determine the firmware version or guarantee compatibility with other firmware. LED positions are approximated from HID usage IDs, not calibrated for individual layouts. Keyboard keys and strip only; no Stream Deck display, dials or dial-ring control.

## GALLEON safety

The backend uses only volatile live frames, with a command allowlist and acknowledged frame sequencing. It refuses to take over if the keyboard is already in host mode or if unsolicited reports are observed, caps updates at 20 FPS, polls the mode every second, and latches off after the first connection or transmission failure until FTL is restarted. Never run two lighting controllers against the GALLEON concurrently. Normal release attempts to restore and verify onboard mode; if foreign traffic is detected it yields without issuing release commands. A forced exit, lost session or hardware error can leave the keyboard in host mode or interrupt typing. Unplug and reconnect the keyboard if needed, and keep another input device available while testing. No independent recovery process is installed. Actual Windows HID transport was validated on one unit as described above; broader firmware compatibility is not established. The documented protocol was independently implemented from the [GalleonCore live protocol documentation](https://github.com/Paullux/GalleonCore/blob/11c958ce5a217a3b6334407cc3c841974aa7bd23/docs/protocol/README.md) and [live driver reference](https://github.com/Paullux/GalleonCore/tree/11c958ce5a217a3b6334407cc3c841974aa7bd23/lib/keyboard). Credit to Paul Woisard and Aaryush1. No upstream binaries or source files are bundled.

The experimental Windows Dynamic Lighting bridge from 0.2.0 is removed. If previously installed separately, it is not automatically uninstalled. Existing settings for the original backends are retained; GALLEON is disabled by default.

## Effects

Album Sync, Beat Pulse, Bass Onset Pulse (FTL's bass-band beat detector, not continuous spectrum intensity), Lyric Wave, Karaoke Progress, Track Progress, Ambient Flow, Instrumental Glow and Track Transition. Choose album/FTL accent or custom primary and secondary colours, brightness, animation speed and 5–30 requested updates per second. Actual rates depend on SDK and hardware latency. Lyrics use FTL timing; when end timings are unavailable the engine estimates an end using the next line or an eight-second cap. No chorus detection or continuous FFT spectrum is exposed by the current public add-on API; these are not implemented. Track transitions are an effect mode, not a global overlay.

## Lifecycle and limitations

The add-on runs one worker per backend. No network request is performed on the Qt GUI thread. All device traffic is local. Playback pause, idle and disabling the add-on release active sessions. Razer/iCUE are expected to return to the manufacturer's effects after disconnect; restoration on physical devices is not verified. OpenRGB can restore the initial Direct-mode colours on a normal release; it cannot guarantee recovery after a crash or unplug. Native SDK calls cannot be forcibly interrupted safely, so shutdown is best effort. Use conservative brightness and avoid pulse modes if sensitive to flashing lights.

Beat and album colour support uses compatibility wrappers around the current FTL Overlay.on_beat and Overlay.on_cover methods. The wrappers preserve original functionality and are removed on disable; upstream changes or other patching add-ons may affect compatibility. HUD colour and pulse observation are a fallback while the overlay is visible. The current FTL Qt beat signal binds its slot during startup, so a restart is required for reliable hidden-overlay beat sync after enabling the add-on. Real-time beat delivery when the overlay is hidden depends on FTL continuing to dispatch the underlying audio event. Restart after installation or switch songs to obtain a fresh track and lyrics event. No core modification required. No extra Python dependencies; PyQt6 is supplied by the existing FTL runtime.

## SDK references

- Razer Chroma REST: https://assets.razerzone.com/dev_portal/REST/html/index.html
- Corsair iCUE SDK: https://corsairofficial.github.io/cue-sdk/
- OpenRGB SDK protocol: https://github.com/CalcProgrammer1/OpenRGB/blob/master/Documentation/OpenRGBSDK.md
