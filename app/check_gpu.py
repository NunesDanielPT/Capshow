"""Last setup step: make sure PyTorch can really use the graphics card."""
import os
import sys

import torch

if torch.cuda.is_available():
    print("GPU:", torch.cuda.get_device_name(), torch.ones(8, device="cuda").sum().item())
elif not os.environ.get("CAPSHOW_CPU"):
    print("@@erro O PyTorch não consegue usar a placa NVIDIA. Atualiza o driver em nvidia.com e tenta de novo.")
    sys.exit(1)
