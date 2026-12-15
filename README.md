<p align="center"><img src="logo/capshow.png" width="96" alt="CAPSHOW"></p>

# CAPSHOW

Live AI captions for events on Windows. Speech from the sound desk becomes captions on screen, transcribed locally on the GPU in European Portuguese or English. Part of [ShowKit](https://github.com/NunesDanielPT/launcher-catalog).

**Status: in development, no installable version yet.** The first step is choosing the speech engine with [`engine-bench`](engine-bench). The v1 plan is in [docs/PLAN.md](docs/PLAN.md).

## Engine bench

Plays audio in real time through each candidate engine and reports word errors, caption delay and GPU memory. Needs Windows 10/11, an NVIDIA GPU and about 25 GB of free disk space.

1. Download this repository as a ZIP and extract it to a short path such as `C:\CAPSHOW`.
2. In `engine-bench`, run `1-instalar.bat`. Everything stays inside that folder.
3. Put Portuguese audio in `audio\pt` and English audio in `audio\en` (MP3, WAV, M4A...).
4. Run `2-testar.bat`. It takes 3 minutes from each file, starting at minute 5. Change that with `2-testar.bat --inicio 10 --minutos 5`.
5. In `resultados`, correct each `.referencia.txt` while listening to the matching `.excerto.wav`, then run `3-recalcular.bat` to get the error rates.

| Engine | Used for | Model |
|---|---|---|
| Nemotron 3.5 ASR Streaming | Portuguese and English | `nvidia/nemotron-3.5-asr-streaming-0.6b` |
| CAMÕES (Whisper large-v3 fine-tune) | Portuguese | `amalia-llm/CAMOES-whisper-asr` |
| Whisper large-v3 turbo | English, and the reference draft | `openai/whisper-large-v3-turbo` |

The CAMÕES model card states no licence, so it is for evaluation only until that is cleared up.

Created by **Daniel Nunes** · [github.com/NunesDanielPT](https://github.com/NunesDanielPT)
