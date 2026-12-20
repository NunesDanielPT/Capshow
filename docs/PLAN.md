# CAPSHOW v1 plan

**Status, 0.7.1:** everything below is in except trying Blackmagic on a real card, the long soak test on real hardware, and the choice of a larger model for stronger machines.

## Decisions

- **Platform:** Windows, a WebView2 window in C# over a local Python server. The speech engine (Nemotron 3.5) runs in its own process and restarts without dropping the outputs.
- **Hardware:** must run on an RTX 4060 laptop, and on any other PC: AMD (ROCm) and Intel (XPU) cards, or the processor as the last resort. The app detects the GPU and suggests a setup; stronger machines can pick a larger model.
- **Audio in:** sound card, Dante (Dante Virtual Soundcard) or a network stream. Speech only.
- **Languages:** European Portuguese and English, switched by hand with one button.
- **Delay, set per project:** Fast (about 1 s) or Reliable (about 1.5 s, the most this engine can use).
- **No correction before air.** Captions go straight to the outputs.
- **Control:** on-screen buttons and keyboard shortcuts. No Companion.

## Stream input

The user pastes an address (RTMP, SRT, HLS or a web page with video such as YouTube). Only the audio is decoded; the video is discarded. The app reconnects by itself and warns when the stream drops. Captions follow the audio as it arrives, so they trail a picture of the same stream by the chosen caption delay.

## Translation

English to Portuguese and Portuguese to English, running locally. Each output shows the original, the translation, or both. A translation needs a whole phrase before it is reliable, so it appears later than the original. The models are OPUS-MT, with common Brazilian forms turned into European Portuguese.

## Outputs

| Output | Transparency |
|---|---|
| HDMI, fullscreen | Chroma key colour, selectable |
| NDI | Alpha channel |
| Web page | Transparent background |
| Blackmagic, key + fill | The user assigns which connector is key and which is fill |
| Blackmagic, single output | Chroma key colour |

The web page is served by the app on the local network and opens as a browser input in vMix, OBS or similar, or in any browser. It uses the style of the event, has one address per language, and the user picks which network card it listens on. If the connection drops it recovers by itself.

Blackmagic devices are detected automatically and every input and output is listed. Key + fill from one device is offered only when the device reports support for it; any two outputs can also be paired.

## Caption style

Font, size, weight, colour, outline, shadow (colour, offset, blur, opacity), background box, position, alignment, margins, and 1 or 2 lines. Styles are saved per event. Chroma outputs warn about soft shadows and semi-transparent boxes, which do not key cleanly.

## Steps

1. Engine bench: choose the engine on real hardware.
2. App shell, settings and engine process.
3. Audio input (sound card, Dante, stream) with level meter and signal-loss warning.
4. Caption renderer and style editor.
5. Outputs: HDMI, NDI, web page, Blackmagic.
6. Translation between English and Portuguese.
7. Names and terms list per event, with automatic replacements.
8. Clear, hide, pause; transcript saved continuously; SRT and TXT export.
9. Four-hour soak test, installer, updates, first release in ShowKit.

## Installer contract with ShowKit

- Asset: `CAPSHOW-Setup-<version>.exe` (Inno Setup)
- AppId: `{D9252315-8FE1-46D9-9A0C-D79C6E751A91}`
- Executable: `CAPSHOW.exe`
