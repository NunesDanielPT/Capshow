<p align="center"><img src="logo/capshow.png" width="96" alt="CAPSHOW"></p>

# CAPSHOW

Live AI captions for events on Windows. Speech from the sound desk becomes captions on screen, transcribed locally on the GPU in European Portuguese or English. Part of [ShowKit](https://github.com/NunesDanielPT/launcher-catalog).

**Status: in development. Version 0.1.0 is a test version: it compares speech engines and does not put captions on screen yet.** The v1 plan is in [docs/PLAN.md](docs/PLAN.md).

## Engine bench

Plays audio in real time through each candidate engine and reports word errors, caption delay and GPU memory. Needs Windows 10/11, an NVIDIA GPU and about 25 GB of free disk space.

1. Install CAPSHOW from ShowKit, or from [Releases](https://github.com/NunesDanielPT/Capshow/releases/latest).
2. Click **Instalar motores** once. Everything stays inside `%LOCALAPPDATA%\CAPSHOW`.
3. Add Portuguese and English audio (MP3, WAV, M4A...).
4. Click **Testar**. By default it takes 3 minutes from each file, starting at minute 5.
5. Correct each `.referencia.txt` while listening to the matching `.excerto.wav`, then click **Recalcular** to get the error rates.

Uninstalling removes the engines and models but keeps your audio and results.

| Engine | Used for | Model |
|---|---|---|
| Nemotron 3.5 ASR Streaming | Portuguese and English | `nvidia/nemotron-3.5-asr-streaming-0.6b` |
| CAMÕES (Whisper large-v3 fine-tune) | Portuguese | `amalia-llm/CAMOES-whisper-asr` |
| Whisper large-v3 turbo | English, and the reference draft | `openai/whisper-large-v3-turbo` |

The CAMÕES model card states no licence, so it is for evaluation only until that is cleared up.

Created by **Daniel Nunes** · [github.com/NunesDanielPT](https://github.com/NunesDanielPT)
