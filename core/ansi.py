"""
Shared ANSI colour constants, _c() formatter, and _pulse() helper.

Imported by session.py and core/commands.py so colour constants and
the debugflow pulse helper are defined exactly once.

Usage:
    from core.ansi import _c, _C_GREEN, _C_CYAN, _C_DIM, _C_BOLD, _pulse
"""

# ── Colour codes ──────────────────────────────────────────────────────────────
_C_RESET  = "\033[0m"
_C_BOLD   = "\033[1m"
_C_DIM    = "\033[2m"
_C_GREEN  = "\033[92m"
_C_YELLOW = "\033[93m"
_C_RED    = "\033[91m"
_C_CYAN   = "\033[96m"
_C_BLUE   = "\033[94m"

# Aliases for callers that prefer the short names
RESET  = _C_RESET
BOLD   = _C_BOLD
DIM    = _C_DIM
GREEN  = _C_GREEN
YELLOW = _C_YELLOW
RED    = _C_RED
CYAN   = _C_CYAN
BLUE   = _C_BLUE


def _c(text: str, *codes: str) -> str:
    """Wrap *text* with the given ANSI *codes*, then reset."""
    return "".join(codes) + text + _C_RESET


# Alias for callers that prefer a short name without the underscore
c = _c


# ── debugflow pulse (no-op when not connected) ────────────────────────────────

def _pulse(node_name: str, params=None, returns=None, node_type="pulse",
           file=None, line=None, module=None, duration_ms=None):
    try:
        from debugflow.flow_bridge import Flow
        if Flow._connected:
            Flow.pulse(
                node=node_name, params=params, returns=returns,
                node_type=node_type, file=file, line=line,
                module=module, duration_ms=duration_ms,
            )
    except Exception:
        pass
