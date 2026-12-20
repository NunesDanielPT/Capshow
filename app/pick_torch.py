"""Setup step: installs the PyTorch build that suits this computer's graphics card.

NVIDIA (CUDA), Intel Arc and Core Ultra (XPU), recent AMD Radeon and Ryzen AI (ROCm), or the processor
for everything else. check_gpu.py then tries the card for real, and calls this with --cpu if it fails.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV = ROOT / ".venv"
UV = ROOT / "ferramentas" / "uv.exe"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
AMD_URL = "https://repo.radeon.com/rocm/windows/rocm-rel-7.2.1/"
AMD = [AMD_URL + n for n in ("rocm_sdk_core-7.2.1-py3-none-win_amd64.whl", "rocm_sdk_devel-7.2.1-py3-none-win_amd64.whl", "rocm_sdk_libraries_custom-7.2.1-py3-none-win_amd64.whl",
                             "rocm-7.2.1.tar.gz", "torch-2.9.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl")]
AMD_AUDIO = AMD_URL + "torchaudio-2.9.1%2Brocm7.2.1-cp312-cp312-win_amd64.whl"
# Cards that AMD's PyTorch for Windows runs on: Radeon RX 7000 and 9000, Radeon PRO W7000, Ryzen AI 300 and Max.
AMD_OK = re.compile(r"RX\s?(7[6-9]\d\d|9\d\d\d)|PRO W7\d\d\d|AI PRO R9\d\d\d|Radeon\(TM\) 8[0-9]{2}[0-9]?S|Radeon 8[0-9]{2}[0-9]?S|Radeon\(TM\) 8[89]0M|Radeon 8[89]0M", re.I)
# Intel cards that PyTorch supports: Arc A and B, and Core Ultra with Arc graphics.
INTEL_OK = re.compile(r"\bArc\b", re.I)


def cards():
    """Names of the graphics cards Windows knows about."""
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}  # setup.bat clears it; PowerShell rebuilds it
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name | ConvertTo-Json"],
                             capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW, env=env).stdout
        names = json.loads(out or "[]")
        names = [names] if isinstance(names, str) else [n for n in names if n]
        if names:
            return names
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    try:  # older Windows
        out = subprocess.run(["wmic", "path", "win32_videocontroller", "get", "name"], capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW).stdout
        return [l.strip() for l in out.splitlines()[1:] if l.strip()]
    except (OSError, subprocess.TimeoutExpired):
        return []


def choose(names):
    """(backend, card) — the best card wins: NVIDIA, then AMD, then Intel."""
    forced = os.environ.get("CAPSHOW_BACKEND")
    if forced:
        return forced, forced
    for test, kind in ((lambda n: "NVIDIA" in n.upper(), "nvidia"), (lambda n: "AMD" in n.upper() or "RADEON" in n.upper(), "amd"), (lambda n: "INTEL" in n.upper(), "intel")):
        for n in names:
            if test(n) and (kind == "nvidia" or (kind == "amd" and AMD_OK.search(n)) or (kind == "intel" and INTEL_OK.search(n))):
                return kind, n
    return "cpu", next((n for n in names if "basic" not in n.lower() and "hyper-v" not in n.lower()), "")


def pip(*args):
    cmd = [str(UV), "pip", "install", "--python", str(VENV)] if UV.exists() else [sys.executable, "-m", "pip", "install"]
    print("+", " ".join(cmd[1:] + list(args))[:300], flush=True)
    if subprocess.run(cmd + list(args)).returncode:
        sys.exit(1)


def install(kind):
    reinstall = ["--reinstall-package", "torch"] if (VENV / "motor.txt").exists() else []
    if kind == "amd":
        # uv refuses AMD's wheels (an "amdclang++" command name), so these go through pip, without a cache outside this folder.
        pip("pip")
        cmd = [str(VENV / "Scripts" / "python.exe"), "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check", *AMD]
        print("+", " ".join(cmd[1:])[:300], flush=True)
        if subprocess.run(cmd).returncode:
            sys.exit(1)
    else:
        pip(*reinstall, "torch", "--torch-backend=" + {"nvidia": "auto", "intel": "xpu", "cpu": "cpu"}[kind])
    (VENV / "motor.txt").write_text(kind)


def audio_args():
    """torchaudio for the voice. AMD's torch needs AMD's own torchaudio; the others take it from PyPI, as before."""
    kind = (VENV / "motor.txt").read_text().strip() if (VENV / "motor.txt").exists() else "nvidia"
    return [AMD_AUDIO] if kind == "amd" else ["torchaudio"]


if __name__ == "__main__":
    if "--cpu" in sys.argv:
        kind, card = "cpu", ""
    else:
        names = cards()
        print("Placas:", ", ".join(names) or "nenhuma", flush=True)
        kind, card = choose(names)
    label = {"nvidia": "NVIDIA", "intel": "Intel", "amd": "AMD", "cpu": "processador"}[kind]
    print(f"@@placa {card + ' ' if card and kind != 'cpu' else ''}({label})", flush=True)
    install(kind)
