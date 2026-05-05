"""
Inspector — local-variable introspection for NeuralSimulator.

Extracted from simulator.py to keep each module under 200 lines.
Handles safe repr, value metadata (types, shapes, zero-flags),
and frame snapshot capture.
"""

from typing import Any, Dict


def safe_repr(val: Any, max_len: int = 300) -> str:
    try:
        r = repr(val)
        return r[:max_len] + "..." if len(r) > max_len else r
    except Exception:
        return "<repr failed>"


def inspect_value(val: Any) -> Dict:
    """Return a metadata dict for a single local variable value."""
    info: Dict = {"type": type(val).__name__, "repr": safe_repr(val)}

    if isinstance(val, bool):
        info["value"] = val
    elif isinstance(val, (int, float)):
        info["value"] = val
        if val == 0:
            info["zero_warning"] = True
    elif isinstance(val, (list, tuple)):
        info["len"] = len(val)
        if val:
            info["element_type"] = type(val[0]).__name__
            if isinstance(val[0], (int, float)):
                info["sample"] = list(val[:6])
    elif isinstance(val, dict):
        info["len"]         = len(val)
        info["keys_sample"] = list(val.keys())[:8]
    elif isinstance(val, str):
        info["len"] = len(val)

    # Optional torch tensor introspection
    try:
        import torch
        if isinstance(val, torch.Tensor):
            info["shape"]  = list(val.shape)
            info["dtype"]  = str(val.dtype)
            info["device"] = str(val.device)
            if val.numel() == 1:
                info["scalar_value"] = val.item()
                if val.item() == 0:
                    info["zero_warning"] = True
    except ImportError:
        pass

    return info


def snapshot_frame(frame) -> Dict:
    """Capture all non-dunder locals in a frame as inspect_value dicts."""
    return {
        k: inspect_value(v)
        for k, v in frame.f_locals.items()
        if not k.startswith("__")
    }
