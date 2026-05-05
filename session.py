"""
Session — interactive chat-style entry point for NeuralSpine.

Usage:
    python session.py
    python session.py --model /path/to/model.gguf
    python session.py --target test/test.py

All _cmd_* handlers live in core/commands.py (SessionCommands mixin).
ANSI helpers live in core/ansi.py.
"""

import sys
import signal
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from monitor.tracker   import sentinel
from core.llm_loader   import load_llm, print_backend_info
from core.ansi         import _c, _C_BOLD, _C_DIM, _C_GREEN, _C_YELLOW, _C_CYAN, _C_BLUE, _pulse
from core.commands     import SessionCommands

# ── UI strings ────────────────────────────────────────────────────────────────

_BANNER = f"""
{_c('╔══════════════════════════════════════════════════════╗', _C_BLUE, _C_BOLD)}
{_c('║', _C_BLUE, _C_BOLD)}  {_c('NeuralSpine', _C_CYAN, _C_BOLD)}  {_c('—  Autonomous Debug Engine', _C_DIM)}          {_c('║', _C_BLUE, _C_BOLD)}
{_c('║', _C_BLUE, _C_BOLD)}  {_c('Plan · Simulate · Heal · Build · Memory', _C_DIM)}        {_c('║', _C_BLUE, _C_BOLD)}
{_c('╚══════════════════════════════════════════════════════╝', _C_BLUE, _C_BOLD)}
"""

_HELP = f"""
{_c('Commands', _C_BOLD, _C_CYAN)} {_c('(type naturally or use shortcuts):', _C_DIM)}
  {_c('plan',        _C_GREEN)}  / p    →  Diagnose target (run sim first to capture DNA)
  {_c('sim',         _C_GREEN)}  / s    →  Simulate execution and capture Error DNA
  {_c('heal',        _C_GREEN)}  / h    →  Full autonomous repair loop
  {_c('build',       _C_GREEN)}  / b    →  Scaffold a new project from a description
  {_c('memory',      _C_GREEN)}  / m    →  Show long-term memory stats
  {_c('rollback',    _C_GREEN)}  / rb   →  View & restore snapshot checkpoints (with labels)
  {_c('projects',    _C_GREEN)}         →  List built projects
  {_c('target <f>',  _C_GREEN)}         →  Change the active target file
  {_c('model <path>',_C_GREEN)}         →  Load a GGUF model at runtime
  {_c('config',      _C_GREEN)}         →  Show hardware/backend config
  {_c('stats',       _C_GREEN)}         →  Show mutation stats
  {_c('help',        _C_GREEN)}         →  This message
  {_c('exit / quit', _C_YELLOW)}        →  Exit
"""

# ── Intent routing ────────────────────────────────────────────────────────────

_INTENT_MAP = {
    "plan":     ["plan", "p", "diagnose", "analyse", "analyze", "inspect"],
    "sim":      ["sim", "s", "simulate", "run", "trace", "test"],
    "heal":     ["heal", "h", "fix", "repair", "autonomous", "auto"],
    "build":    ["build", "b", "scaffold", "create", "new project"],
    "memory":   ["memory", "m", "mem", "history", "past"],
    "projects": ["projects", "project list", "ls projects", "list projects"],
    "config":   ["config", "backend", "gpu", "hardware", "show config"],
    "stats":    ["stats", "mutations", "report"],
    "help":     ["help", "?"],
    "exit":     ["exit", "quit", "q", "bye"],
    "target":   ["target", "file", "set file", "change file"],
    "model":    ["model", "llm", "load model"],
    "rollback": ["rollback", "rb", "restore", "revert", "undo"],
}


def _classify_intent(text: str) -> str:
    low = text.lower().strip()
    for intent, keywords in _INTENT_MAP.items():
        for kw in keywords:
            if low == kw or low.startswith(kw + " "):
                return intent
    return "unknown"


def _try_connect_debugflow() -> bool:
    try:
        from debugflow.flow_bridge import Flow
        Flow.init("neuralspine")
        return Flow._connected
    except Exception:
        return False


def _fmt_target(target: str) -> str:
    return Path(target).name


# ─────────────────────────────────────────────────────────────────────────────

class Session(SessionCommands):
    """Interactive REPL session. Command logic lives in SessionCommands."""

    def __init__(self, target: str = "test/test.py", model_path: str = None):
        self.root           = _ROOT
        self.target         = target
        self.model_path     = model_path
        self.llm_callable   = None
        self.backend        = "stub"
        self.flow_connected = False
        self._orchestrator  = None
        self._session_start = time.time()
        self._interrupted   = False

    # ── SIGINT ────────────────────────────────────────────────────────────────

    def _install_signal_handler(self):
        def _handler(sig, frame):
            self._interrupted = True
            print(
                f"\n{_c('  Ctrl+C caught — current operation interrupted.', _C_YELLOW)}"
                f"\n  Type {_c('exit', _C_YELLOW)} to quit, or continue."
            )
        signal.signal(signal.SIGINT, _handler)

    # ── Orchestrator lifecycle ────────────────────────────────────────────────

    def _get_orchestrator(self):
        if self._orchestrator is None:
            from run import Orchestrator
            self._orchestrator = Orchestrator(target=self.target,
                                              llm_callable=self.llm_callable)
        return self._orchestrator

    def _reset_orchestrator(self):
        self._orchestrator = None

    # ── Prompt string ─────────────────────────────────────────────────────────

    def _prompt_str(self) -> str:
        llm_tag = (_c(f"[{self.backend}]", _C_DIM) if self.backend != "stub"
                   else _c("[stub]", _C_DIM))
        return (f"{_c('NeuralSpine', _C_BLUE, _C_BOLD)}"
                f" {_c('[', _C_DIM)}{_c(_fmt_target(self.target), _C_CYAN)}{_c(']', _C_DIM)}"
                f" {llm_tag} {_c('>', _C_BOLD)} ")

    # ── Boot ──────────────────────────────────────────────────────────────────

    def boot(self):
        print(_BANNER)
        self._install_signal_handler()
        self.flow_connected = _try_connect_debugflow()
        entry_point = str(self.root / "session.py")

        if self.flow_connected:
            print(f"  {_c('debugflow', _C_GREEN)}  : connected")
            print(f"  {_c('entry', _C_DIM)}      : {entry_point}")
            print(f"  {_c('tip', _C_DIM)}        : Press Ctrl+Alt+F to open the flow HUD")
            _pulse("NeuralSpine.boot", params={"target": self.target},
                   node_type="processing", file=entry_point, line=1, module="session")
        else:
            print(f"  {_c('debugflow', _C_DIM)}  : not running  (debugflow activate to enable HUD)")

        self.llm_callable, self.backend, self.model_path = load_llm(
            self.root, model_path=self.model_path
        )
        print(
            f"  {_c('LLM', _C_GREEN if self.llm_callable else _C_YELLOW)}"
            f"       : {'loaded  [' + self.backend.upper() + ']' if self.llm_callable else 'stub mode  (prompts → logs/pending_prompt.txt)'}"
        )
        print(f"  {_c('target', _C_CYAN)}    : {self.target}")

        context_dir = self.root / "context"
        cache_file  = context_dir / "cache.json"
        cache_tag   = (_c("present", _C_GREEN) if cache_file.exists()
                       else _c("absent (created by ContextStream on first scan)", _C_DIM))
        print(f"  {_c('context/', _C_DIM)}   : project_summary.json  |  cache.json → {cache_tag}")
        print(f"  {_c('projects/', _C_DIM)}  : {self.root.parent / 'projects'}")
        print(f"  {_c('backups/', _C_DIM)}   : {len(list((self.root / 'backups').glob('*.bak')))} snapshot(s) — type {_c('rollback', _C_CYAN)} to view")
        print()

        _pulse("NeuralSpine.boot", returns={"backend": self.backend, "target": self.target},
               node_type="success", file=entry_point, line=1, module="session", duration_ms=0)
        print(_HELP)

    # ── Run loop ──────────────────────────────────────────────────────────────

    def run(self):
        self.boot()
        while True:
            self._interrupted = False
            try:
                raw = input(self._prompt_str()).strip()
            except (EOFError, KeyboardInterrupt):
                print(f"\n{_c('  Shutting down gracefully.', _C_DIM)}")
                self._print_time_summary()
                _pulse("NeuralSpine.exit", node_type="success")
                break

            if self._interrupted or not raw:
                continue

            intent = _classify_intent(raw)

            if intent == "exit":
                print(f"  {_c('Goodbye.', _C_DIM)}")
                self._print_time_summary()
                _pulse("NeuralSpine.exit", node_type="success")
                break
            elif intent == "help":
                print(_HELP)
            elif intent == "config":
                print_backend_info(self.root)
            elif intent == "stats":
                self._cmd_stats()
            elif intent == "memory":
                self._cmd_memory()
            elif intent == "projects":
                self._cmd_projects()
            elif intent == "rollback":
                self._cmd_rollback()
            elif intent == "target":
                parts = raw.split(maxsplit=1)
                if len(parts) > 1:
                    self._set_target(parts[1].strip())
                else:
                    print(f"  Current target: {_c(self.target, _C_CYAN)}")
                    new = input("  New target path: ").strip()
                    if new:
                        self._set_target(new)
            elif intent == "model":
                parts = raw.split(maxsplit=1)
                path  = parts[1].strip() if len(parts) > 1 else input("  GGUF model path: ").strip()
                if path:
                    self._load_model(path)
            elif intent == "plan":
                self._cmd_plan()
            elif intent == "sim":
                self._cmd_simulate()
            elif intent == "heal":
                self._cmd_heal()
            elif intent == "build":
                parts = raw.split(maxsplit=1)
                desc  = parts[1].strip() if len(parts) > 1 else input("  Describe the project: ").strip()
                if desc:
                    self._cmd_build(desc)
            else:
                if self.llm_callable:
                    self._chat_route(raw)
                else:
                    print(f"  Unknown command. Type {_c('help', _C_CYAN)} for options.")

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _set_target(self, path: str):
        self.target = path
        self._reset_orchestrator()
        print(f"  Target → {_c(self.target, _C_CYAN)}")
        sentinel.framework_log.info(f"SESSION: Target changed → {self.target}")

    def _load_model(self, path: str):
        fn, backend, mp = load_llm(self.root, model_path=path)
        if fn:
            self.llm_callable, self.backend, self.model_path = fn, backend, mp
            self._reset_orchestrator()
            print(f"  Model loaded  [{_c(backend.upper(), _C_GREEN)}]")
        else:
            print(f"  {_c('Failed to load model — staying in stub mode.', _C_YELLOW)}")

    def _chat_route(self, raw: str):
        try:
            response = self.llm_callable(f"You are NeuralSpine assistant. {raw}")
            print(f"\n  {_c('AI', _C_CYAN)}: {response}\n")
        except Exception as e:
            print(f"  {_c(f'LLM error: {e}', _C_YELLOW)}")

    def _print_time_summary(self):
        elapsed = time.time() - self._session_start
        m, s    = divmod(int(elapsed), 60)
        print(f"\n  {_c('Session time:', _C_DIM)} {m}m {s}s\n")


# ── CLI entry point ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="NeuralSpine interactive session")
    p.add_argument("--target", "-t", default="test/test.py")
    p.add_argument("--model",  "-m", default=None)
    args = p.parse_args()
    Session(target=args.target, model_path=args.model).run()
