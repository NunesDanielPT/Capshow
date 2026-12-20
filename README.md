<p align="center"><img src="logo/capshow.png" width="96" alt="CAPSHOW"></p>

# CAPSHOW

Live captions and translation for events on Windows. Speech from the sound desk, Dante or a stream becomes captions in European Portuguese or English, translated into the other language. Everything runs locally, on the graphics card or the processor, and works without internet after the first setup. Part of [ShowKit](https://github.com/NunesDanielPT/launcher-catalog).

## Features

- **Audio:** sound card, Dante Virtual Soundcard, or a stream (SRT, RTMP, RTSP, UDP, HTTPS and pages such as YouTube). Locked while live.
- **Sound desk:** input, translator and master channels with faders, mutes and meters. Each output (sound card, NDI, HDMI, web page) gets the master, only the input or only the translator, at its own level. The operator listens to any of them without touching the outputs. Optional ducking lowers the input while the translator speaks.
- **Blackmagic output:** finds DeckLink and UltraStudio cards and lists their connectors. Key and fill on two outputs you choose, key and fill split by the card, chroma on a single output, or captions over the incoming video. 720p, 1080i, 1080p and 2160p, with the desk's sound on the SDI. Needs Blackmagic Desktop Video 12 or later.
- **Event platform:** sends captions, the floor and the spoken translation to a room on the internet, all on one connection (or the sound by WebRTC). It calls out, so the venue needs no open ports, and catches up by itself after a connection failure. Format in [docs/PLATFORM.md](docs/PLATFORM.md).
- **Sound on phones:** `/som` on the web page lets people in the room hear the translation on their own headphones.
- **Spoken translation:** an artificial voice reads each translation in Portuguese, English, French or German (optional download).
- **More languages:** Spanish, French, German, Italian, Dutch, Polish, Romanian, Swedish, Ukrainian and Russian, downloaded from Settings with a live log.
- **Interface** in Portuguese and English, with a short tutorial and updates from GitHub inside the app.
- **Outputs, switchable while live:** NDI with transparency, a transparent web page for vMix or OBS, and fullscreen HDMI on a key colour. NDI and HDMI each show the original, the translation or both, and the web page has one address for each.
- **Preview** of what is on air, drawn from the same picture the outputs use.
- **Transcript** saved phrase by phrase with time, original and translation. Exports to TXT, CSV, and SRT in each language.
- **Style** per event: font, size, colours, outline, shadow, box, position, one or two lines.
- **Names and terms** per event, corrected before they go on air.

## Install

Install from ShowKit, or from [Releases](https://github.com/NunesDanielPT/Capshow/releases/latest). Needs Windows 10/11 and 20 GB free during the first setup. It runs on NVIDIA cards, AMD Radeon RX 7000/9000 and Ryzen AI, and Intel Arc and Core Ultra; on any other computer it runs on the processor, with captions arriving later. The setup picks the right engine by itself and falls back to the processor if the card fails. Uninstalling removes everything it downloaded and keeps your transcripts and settings.

## Use in vMix

Turn on **Página web**, copy the address, then Add Input > Web Browser at 1920 x 1080. Addresses end in `/legendas/original`, `/legendas/traducao` or `/legendas/ambos`. Add `?som` to carry the desk's sound too.

## Not tried yet

Blackmagic output is checked against simulated cards, not on a real one yet. See [docs/PLAN.md](docs/PLAN.md).

## Code

| Folder | What |
|---|---|
| `app/` | Server, speech worker, caption renderer and interface (Python, HTML) |
| `launcher/` | Windows window and HDMI output (C#, WebView2) |
| `installer/` | Inno Setup script. A new `VERSION` publishes a release |
| `tests/` | End-to-end test with the real models, run on Windows by GitHub Actions |
| `engine-bench/` | Tool that compares speech engines |

To work on the interface without a GPU: `CAPSHOW_FAKE=1 python app/server.py`, then open the printed port on 127.0.0.1.

## Models and licences

Speech: NVIDIA Nemotron 3.5 ASR Streaming 0.6B (OpenMDW 1.1). Translation: OPUS-MT by the University of Helsinki, `opus-mt-tc-big-en-pt` (CC BY 4.0) and `opus-mt-tc-bible-big-roa-en` (Apache 2.0). Voice: Sopro V2 by Samuel Vitorino (Apache 2.0), with synthetic reference voices made with Piper models trained on public domain (LJ Speech) and CC0 (Open Home Foundation) recordings. Extra languages: OPUS-MT, each under CC BY 4.0 or Apache 2.0. Font: Atkinson Hyperlegible Next (OFL). NDI is a registered trademark of Vizrt NDI AB.

Created by **Daniel Nunes** · [github.com/NunesDanielPT](https://github.com/NunesDanielPT)
