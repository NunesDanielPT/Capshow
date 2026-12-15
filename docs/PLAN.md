# CAPSHOW v1 plan

## Decisions

- **Platform:** Windows, C# .NET + WPF. The speech engine runs in its own process and restarts without dropping the outputs.
- **Hardware:** must run on an RTX 4060 laptop. The app detects the GPU and suggests a setup; stronger machines can pick a larger model.
- **Audio in:** sound card or Dante (Dante Virtual Soundcard), speech only.
- **Languages:** European Portuguese and English, switched by hand with one button.
- **Delay, set per project:** Fast (about 1 s, less reliable) or Reliable (about 3 s). These are targets until the engine bench confirms them.
- **No correction before air.** Captions go straight to the outputs.
- **Control:** on-screen buttons and keyboard shortcuts. No Companion.

## Outputs

| Output | Transparency |
|---|---|
| HDMI, fullscreen | Chroma key colour, selectable |
| NDI | Alpha channel |
| Blackmagic, key + fill | The user assigns which connector is key and which is fill |
| Blackmagic, single output | Chroma key colour |

Blackmagic devices are detected automatically and every input and output is listed. Key + fill is offered only when the device reports support for it.

## Caption style

Font, size, weight, colour, outline, shadow (colour, offset, blur, opacity), background box, position, alignment, margins, and 1 or 2 lines. Styles are saved per event. Chroma outputs warn about soft shadows and semi-transparent boxes, which do not key cleanly.

## Steps

1. Engine bench: choose the engine on real hardware.
2. App shell, settings and engine process.
3. Audio input with level meter and signal-loss warning.
4. Caption renderer and style editor.
5. Outputs: HDMI, NDI, Blackmagic.
6. Names and terms list per event, with automatic replacements.
7. Clear, hide, pause; transcript saved continuously; SRT and TXT export.
8. Four-hour soak test, installer, updates, first release in ShowKit.

## Installer contract with ShowKit

- Asset: `CAPSHOW-Setup-<version>.exe` (Inno Setup)
- AppId: `{D9252315-8FE1-46D9-9A0C-D79C6E751A91}`
- Executable: `CAPSHOW.exe`

## v2

Real-time translation. The recognised text and the displayed text are kept separate from v1 so a translator can sit between them.
