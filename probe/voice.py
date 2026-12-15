import subprocess, sys, time, wave, torch
from huggingface_hub import hf_hub_download
REF = {"pt-homem": ("pt/pt_PT/tugão/medium/pt_PT-tugão-medium.onnx", "Bom dia e sejam todos muito bem-vindos. É um prazer estar aqui convosco nesta manhã. Ao longo do dia vamos ouvir várias pessoas, com ideias e experiências diferentes."),
       "en-mulher": ("en/en_US/ljspeech/high/en_US-ljspeech-high.onnx", "Good morning, and a very warm welcome to all of you. It is a pleasure to be here this morning. Throughout the day we will hear from several people, with different ideas and experiences.")}
for name, (v, text) in REF.items():
    hf_hub_download("rhasspy/piper-voices", v + ".json"); m = hf_hub_download("rhasspy/piper-voices", v)
    print(open(hf_hub_download("rhasspy/piper-voices", v.rsplit("/", 1)[0] + "/MODEL_CARD")).read())
    open("t.txt", "w").write(text)
    subprocess.run([sys.executable, "-m", "piper", "-m", m, "-f", f"probe/{name}.wav", "-i", "t.txt"], check=True)
    w = wave.open(f"probe/{name}.wav"); print(name, w.getframerate(), w.getnframes() / w.getframerate(), "s")
from sopro import SoproTTS
t = time.time(); tts = SoproTTS.from_pretrained(device="cpu"); print("load", time.time() - t, "rate", tts.sample_rate, torch.__version__)
for name in REF:
    ref = tts.prepare_reference(ref_audio_path=f"probe/{name}.wav", stream=True)
    for lang, text in (("pt", "Hoje vamos falar sobre o futuro do trabalho e sobre a forma como a tecnologia está a mudar as nossas empresas."), ("en", "Today we are going to talk about the future of work and how technology is changing our companies.")):
        t = time.time(); first = None; n = 0; parts = []
        for c in tts.stream(text, ref=ref, lang=lang):
            first = first or time.time() - t; n += c.shape[-1]; parts.append(c.cpu())
        print(name, lang, "first", round(first, 2), "total", round(time.time() - t, 2), "audio", round(n / tts.sample_rate, 2), parts[0].shape, float(torch.cat(parts, -1).abs().max()))
        tts.save_wav(f"out-{name}-{lang}.wav", torch.cat(parts, -1))
import numpy as np, av
from transformers import AutoModelForRNNT, AutoProcessor
P = "nvidia/nemotron-3.5-asr-streaming-0.6b"; p = AutoProcessor.from_pretrained(P); m = AutoModelForRNNT.from_pretrained(P, dtype=torch.float32)
for name in REF:
    for lang, tag in (("pt", "pt-PT"), ("en", "en-US")):
        r = av.AudioResampler("flt", "mono", 16000); a = np.concatenate([x.to_ndarray().reshape(-1) for f in av.open(f"out-{name}-{lang}.wav").decode(audio=0) for x in r.resample(f)])
        x = p(a, sampling_rate=16000, language=tag, return_tensors="pt"); g = m.generate(**x)
        print("heard", name, lang, p.batch_decode(getattr(g, "sequences", g), skip_special_tokens=True))
