"""Last setup step: make sure the engine really works on the card chosen by pick_torch.py.

Exit 3 means the card failed: setup.bat then installs the processor build and tries again.
"""
import sys

import torch

from device import pick

dev, name = pick()
try:
    x = torch.randn(4, 80, 200, device=dev, dtype=torch.float16 if dev != "cpu" else torch.float32)
    conv = torch.nn.Conv1d(80, 64, 3).to(x.device, x.dtype)
    lstm = torch.nn.LSTM(64, 64, batch_first=True).to(x.device, x.dtype)
    with torch.inference_mode():
        y, _ = lstm(conv(x).transpose(1, 2))
        s = (y @ y.transpose(1, 2)).softmax(-1).sum().item()
    assert s == s  # not NaN
    print("Motor em:", name, flush=True)
except Exception as e:
    print("A placa não funcionou:", repr(e)[:300], flush=True)
    print("@@nota A placa gráfica não funcionou com o motor. O CAPSHOW vai usar o processador, com mais atraso.", flush=True)
    sys.exit(3)
if dev == "cpu":
    print("@@nota Sem placa gráfica compatível: o CAPSHOW vai usar o processador. Funciona, mas as legendas chegam com mais atraso.", flush=True)
