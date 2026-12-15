"""CAPSHOW engine bench: plays each clip in real time through every engine and mode."""
import argparse
import json
import sys
import traceback
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "resultados"
EXT = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".mp4", ".webm"}


def load_audio(path, start, seconds):
    """Decode any common format to 16 kHz mono, reading only the part needed."""
    import av
    chunks, have, want = [], 0, int((start + seconds) * 16000)
    with av.open(str(path)) as f:
        res = av.AudioResampler(format="flt", layout="mono", rate=16000)
        for frame in f.decode(audio=0):
            for r in res.resample(frame):
                chunks.append(r.to_ndarray().reshape(-1))
                have += chunks[-1].size
            if have >= want:
                break
    audio = np.concatenate(chunks) if chunks else np.zeros(0)
    full = audio[int(start * 16000):want].astype(np.float32)
    # Short file: use it from the beginning instead of returning almost nothing.
    return full if len(full) >= 20 * 16000 else audio[:int(seconds * 16000)].astype(np.float32)


def show(piece):
    sys.stdout.write(piece)
    sys.stdout.flush()


def ref_path(clip):
    return OUT / f"{clip['id']}.referencia.txt"


def write_report(results, gpu):
    from metrics import report
    for clip in results:
        text = ref_path(clip).read_text(encoding="utf-8-sig")
        clip["reference"] = text.split()
        clip["corrected"] = text.split() != clip["draft"].split()
        clip["ref_file"] = ref_path(clip).name
    page = OUT / "relatorio.html"
    page.write_text(report(results, gpu), encoding="utf-8")
    print(f"\nRelatório: {page}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutos", type=float, default=3)
    ap.add_argument("--inicio", type=float, default=5, help="minute where the test starts (skips intros)")
    ap.add_argument("--recalcular", action="store_true")
    ap.add_argument("--cpu", action="store_true")
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    data = OUT / "dados.json"
    if a.recalcular:
        if not data.exists():
            sys.exit("Ainda não há resultados. Corre primeiro o 2-testar.bat.")
        d = json.loads(data.read_text(encoding="utf-8"))
        return write_report(d["results"], d["gpu"])

    clips = [(lang, p) for lang in ("pt", "en") for p in sorted((ROOT / "audio" / lang).glob("*"))
             if p.suffix.lower() in EXT]
    if not clips:
        sys.exit("Não encontrei áudio. Põe ficheiros em audio\\pt e audio\\en.")

    import torch
    import engines as E
    from metrics import delays
    cuda = torch.cuda.is_available()
    if not cuda and not a.cpu:
        sys.exit("O PyTorch não vê a GPU NVIDIA. Atualiza o driver e corre de novo o 1-instalar.bat.")
    gpu = torch.cuda.get_device_name() if cuda else "CPU"
    total = len(clips) * a.minutos * 4
    print(f"Máquina: {gpu}\n{len(clips)} ficheiro(s). Conta com cerca de {total:.0f} min, "
          "mais o download dos modelos na primeira vez.")

    results = []
    print("\n== A preparar as referências ==")
    turbo = E.Whisper(E.TURBO, "Whisper turbo")
    for n, (lang, path) in enumerate(clips, 1):
        audio = load_audio(path, a.inicio * 60, a.minutos * 60)
        timed = turbo.offline(audio, lang)
        draft = "".join(w[0] for w in timed).strip()
        clip = dict(id=f"{n}-{lang}", file=path.name, lang=lang, seconds=len(audio) / 16000,
                    timed=timed, draft=draft, runs=[], audio=audio)
        ref_path(clip).write_text(draft, encoding="utf-8")
        # The exact excerpt, so the reference can be corrected while listening.
        import wave
        with wave.open(str(OUT / f"{clip['id']}.excerto.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
            w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
        results.append(clip)
    E.free(turbo)

    plan = [("Nemotron 3.5", E.Nemotron, ("pt", "en")),
            ("CAMÕES (Whisper)", lambda: E.Whisper(E.CAMOES, "CAMÕES (Whisper)"), ("pt",)),
            ("Whisper turbo", lambda: E.Whisper(E.TURBO, "Whisper turbo"), ("en",))]

    def save():
        keep = [{k: v for k, v in c.items() if k != "audio"} for c in results]
        data.write_text(json.dumps(dict(gpu=gpu, results=keep), ensure_ascii=False), encoding="utf-8")

    for name, make, langs in plan:
        todo = [c for c in results if c["lang"] in langs]
        if not todo:
            continue
        print(f"\n== A carregar {name} ==")
        engine, failed = None, None
        try:
            engine = make()
            # First pass compiles GPU kernels; keep it out of the measurements.
            engine.run(todo[0]["audio"][:5 * 16000], todo[0]["lang"], "rapido", lambda _: None)
        except Exception as e:
            traceback.print_exc()
            failed = f"{type(e).__name__}: {str(e)[:200]}"
        for clip in todo:
            for mode in ("rapido", "fiavel"):
                run = dict(engine=name, mode={"rapido": "Rápido", "fiavel": "Fiável"}[mode])
                clip["runs"].append(run)
                if failed:
                    run["error"] = failed
                    continue
                print(f"\n\n-- {name} | {run['mode']} | {clip['file']} --")
                try:
                    if cuda:
                        torch.cuda.empty_cache()
                        torch.cuda.reset_peak_memory_stats()
                    words = engine.run(clip["audio"], clip["lang"], mode, show)
                    d = delays(clip["timed"], words)
                    run.update(words=words, median=float(np.median(d)) if d.size else None,
                               p90=float(np.percentile(d, 90)) if d.size else None,
                               vram=torch.cuda.max_memory_reserved() / 1e9 if cuda else None)
                except Exception as e:
                    traceback.print_exc()
                    run["error"] = f"{type(e).__name__}: {str(e)[:200]}"
                save()
        if engine:
            E.free(engine)
        save()
    write_report(results, gpu)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
