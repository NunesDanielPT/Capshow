"""Synthetic speech with known text, so CI needs no recordings."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT = {
    "pt": ("pt/pt_PT/tugão/medium/pt_PT-tugão-medium.onnx",
           "Bom dia a todos e bem-vindos a este encontro. Hoje vamos falar sobre o futuro do trabalho "
           "e sobre a forma como a tecnologia está a mudar as nossas empresas. Depois da pausa para "
           "o almoço, teremos uma conversa com os nossos convidados."),
    "en": ("en/en_GB/alan/medium/en_GB-alan-medium.onnx",
           "Good morning everyone and welcome to this event. Today we are going to talk about the future "
           "of work and how technology is changing our companies. After the lunch break we will have "
           "a conversation with our guests."),
}

if __name__ == "__main__":
    from huggingface_hub import hf_hub_download
    for lang, (voice, text) in TEXT.items():
        # Piper's own downloader cannot fetch voices with accents in the name.
        hf_hub_download("rhasspy/piper-voices", voice + ".json")
        model = hf_hub_download("rhasspy/piper-voices", voice)
        out = ROOT / "audio" / lang / f"ci-{lang}.wav"
        src = ROOT / "audio" / lang / "ci.txt"
        src.write_text(text, encoding="utf-8")
        subprocess.run([sys.executable, "-m", "piper", "-m", model, "-f", str(out), "-i", str(src)], check=True)
