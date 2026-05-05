"""
LLMLoader — GPU backend auto-detection and model loader.

Detection order:
  1. CUDA    (NVIDIA)
  2. Metal   (Apple Silicon)
  3. Vulkan  (iGPU / AMD / Intel — llama-cpp built with VULKAN=ON)
  4. CPU     (universal fallback)

Config file: spine_config.json in the project root.
Example:
  {
    "model_path": "/path/to/model.gguf",
    "backend": "vulkan",
    "n_gpu_layers": 20,
    "n_ctx": 4096
  }

The backend key is optional — auto-detect runs if omitted.
n_gpu_layers defaults vary by backend (Vulkan=20, CUDA=35, Metal=-1=all).
"""

import json
import platform
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional, Tuple

_CONFIG_FILE = "spine_config.json"

_DEFAULT_CTX    = 4096
_DEFAULT_TOKENS = 1500


def _load_config(project_root: Path) -> dict:
    cfg_path = project_root / _CONFIG_FILE
    if cfg_path.exists():
        try:
            return json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_config(project_root: Path, cfg: dict):
    cfg_path = project_root / _CONFIG_FILE
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def _detect_cuda() -> bool:
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5,
        )
        return result.returncode == 0 and result.stdout.strip() != ""
    except Exception:
        return False


def _detect_metal() -> bool:
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def _detect_vulkan() -> bool:
    try:
        result = subprocess.run(
            ["vulkaninfo", "--summary"],
            capture_output=True, text=True, timeout=5,
        )
        return result.returncode == 0 and "GPU" in result.stdout
    except Exception:
        pass
    try:
        result = subprocess.run(
            ["vulkaninfo"], capture_output=True, text=True, timeout=5,
        )
        return result.returncode == 0
    except Exception:
        return False


def detect_backend() -> Tuple[str, int]:
    """Returns (backend_name, n_gpu_layers)."""
    if _detect_cuda():
        return "cuda", 35
    if _detect_metal():
        return "metal", -1
    if _detect_vulkan():
        return "vulkan", 20
    return "cpu", 0


def _build_llama(model_path: str, backend: str, n_gpu_layers: int, n_ctx: int):
    try:
        from llama_cpp import Llama
    except ImportError:
        raise ImportError(
            "llama-cpp-python is not installed.\n"
            "Install: pip install llama-cpp-python\n"
            "Vulkan : CMAKE_ARGS='-DGGML_VULKAN=on' pip install llama-cpp-python --force-reinstall"
        )
    kwargs = {"model_path": model_path, "n_ctx": n_ctx, "verbose": False}
    if backend == "cpu":
        kwargs["n_gpu_layers"] = 0
    elif backend == "metal":
        kwargs["n_gpu_layers"] = -1
    else:
        kwargs["n_gpu_layers"] = n_gpu_layers
    return Llama(**kwargs)


def load_llm(
    project_root: Path,
    model_path: Optional[str] = None,
    backend: Optional[str] = None,
) -> Tuple[Optional[Callable], str, str]:
    """
    Loads the LLM with the best available backend.
    Returns (llm_callable, backend_used, model_path_used).
    llm_callable is None in stub mode.
    """
    cfg = _load_config(project_root)

    resolved_path    = model_path or cfg.get("model_path")
    resolved_backend = backend or cfg.get("backend")
    n_ctx            = cfg.get("n_ctx", _DEFAULT_CTX)

    if not resolved_path:
        return None, "stub", ""

    if not Path(resolved_path).exists():
        print(f"LLM LOADER: Model not found at '{resolved_path}' — stub mode.")
        return None, "stub", resolved_path

    if resolved_backend:
        n_gpu    = cfg.get("n_gpu_layers", 20)
        detected = resolved_backend
    else:
        detected, n_gpu = detect_backend()

    print(f"LLM LOADER: Backend={detected.upper()}  layers={n_gpu}  ctx={n_ctx}")

    try:
        llm        = _build_llama(resolved_path, detected, n_gpu, n_ctx)
        max_tokens = cfg.get("max_tokens", _DEFAULT_TOKENS)

        def llm_callable(prompt: str) -> str:
            result = llm(prompt, max_tokens=max_tokens, temperature=0.1, stop=["```\n\n"])
            return result["choices"][0]["text"]

        cfg.update({
            "model_path":   resolved_path,
            "backend":      detected,
            "n_gpu_layers": n_gpu,
            "n_ctx":        n_ctx,
        })
        _save_config(project_root, cfg)
        return llm_callable, detected, resolved_path

    except ImportError as e:
        print(f"\nLLM LOADER: {e}\n")
        return None, "stub", resolved_path
    except Exception as e:
        print(f"LLM LOADER: Failed to load model ({e}) — stub mode.")
        return None, "stub", resolved_path


def print_backend_info(project_root: Path):
    cfg      = _load_config(project_root)
    detected, layers = detect_backend()
    print("\n" + "─" * 50)
    print("  HARDWARE DETECTION")
    print(f"  Auto-detected backend : {detected.upper()}")
    print(f"  GPU layers (default)  : {layers}")
    print(f"  Platform              : {platform.system()} {platform.machine()}")
    if cfg:
        print(f"\n  CURRENT CONFIG  ({_CONFIG_FILE})")
        for k, v in cfg.items():
            print(f"    {k:<18}: {v}")
    else:
        print(f"\n  No {_CONFIG_FILE} found — will use auto-detect.")
    print("─" * 50 + "\n")
