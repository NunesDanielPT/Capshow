"""Which device runs the engines: NVIDIA or AMD (torch.cuda), Intel (torch.xpu), or the processor."""
import os


def pick():
    """(device, name for people)"""
    import torch
    if os.environ.get("CAPSHOW_DEVICE") != "cpu":
        try:
            if torch.cuda.is_available():
                return "cuda", torch.cuda.get_device_name()
            if hasattr(torch, "xpu") and torch.xpu.is_available():
                return "xpu", torch.xpu.get_device_name()
        except Exception:
            pass
    return "cpu", "Processador"


def dtype(dev):
    import torch
    return torch.float32 if dev == "cpu" else torch.float16


def peak(dev):
    """GB of graphics memory the engines took at most."""
    import torch
    try:
        return round((torch.cuda if dev == "cuda" else torch.xpu).max_memory_reserved() / 1e9, 1) if dev != "cpu" else None
    except Exception:
        return None
