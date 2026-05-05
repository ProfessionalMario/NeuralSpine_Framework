"""
NeuralSimulator — sys.settrace execution tracer and Error DNA builder.

Loads error pattern templates from data/error_patterns.json.
Uses core/inspector.py for all local-variable introspection.
Detects cross-module crashes and flags them in the DNA dict.

Writes logs/error_dna.json on crash.

Standalone:
    python -m core.simulator test/test.py
"""

import sys
import re
import time
import json
import traceback as tb_module
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional

from core.inspector import inspect_value, snapshot_frame

_FRAMEWORK_ROOT = Path(__file__).resolve().parent.parent
_DATA_FILE      = _FRAMEWORK_ROOT / "data" / "error_patterns.json"
_DEFAULT_PATTERN = {
    "severity":   "UNKNOWN",
    "hypothesis": "{message}",
    "guard":      None,
}


class NeuralSimulator:

    def __init__(self, project_root: Path = None):
        self.project_root = (project_root or _FRAMEWORK_ROOT).resolve()
        self.log_dir      = self.project_root / "logs"
        self.log_dir.mkdir(exist_ok=True)

        try:
            self._patterns: Dict = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
        except Exception:
            self._patterns = {}

        self._target_file:      Optional[str] = None
        self._call_stack:       List[Dict]    = []
        self._entry_snapshots:  Dict[str, Dict] = {}
        self._error_dna:        Optional[Dict]  = None

    # ── Pattern detection ─────────────────────────────────────────────────────

    def _detect_pattern(self, exc_type, exc_value, crash_frame) -> Dict:
        name    = exc_type.__name__ if exc_type else "UnknownError"
        message = str(exc_value)
        locals_ = crash_frame.f_locals if crash_frame else {}
        rule    = self._patterns.get(name, _DEFAULT_PATTERN)

        severity       = rule.get("severity", "UNKNOWN")
        hypothesis_tpl = rule.get("hypothesis", "{message}")
        guard_tpl      = rule.get("guard") or ""
        suspected_var: Optional[str] = None
        hypothesis = ""
        guard      = ""

        if name == "ZeroDivisionError":
            zeros     = [k for k, v in locals_.items()
                         if not isinstance(v, bool) and isinstance(v, (int, float)) and v == 0]
            suspect   = zeros[0] if zeros else "unknown_divisor"
            suspected_var = suspect
            hypothesis = hypothesis_tpl.format(suspect=suspect)
            guard      = guard_tpl.format(suspect=suspect)

        elif name == "AttributeError":
            m = re.search(r"'(\w+)' object has no attribute '(\w+)'", message)
            if m:
                obj, attr = m.group(1), m.group(2)
                obj_var   = next((k for k, v in locals_.items()
                                  if type(v).__name__ == obj), "obj")
                hypothesis = rule.get("hypothesis", "{message}").format(obj=obj, attr=attr)
                guard      = guard_tpl.format(obj=obj, attr=attr, obj_var=obj_var)
            else:
                hypothesis = f"AttributeError: {message}"

        else:
            try:
                hypothesis = hypothesis_tpl.format(message=message)
            except KeyError:
                hypothesis = f"{name}: {message}"
            guard = ""

        return {
            "error_type":         name,
            "severity":           severity,
            "hypothesis":         hypothesis,
            "suspected_variable": suspected_var,
            "suggested_guard":    guard or None,
        }

    # ── sys.settrace machinery ────────────────────────────────────────────────

    def _make_trace_fn(self):
        target          = self._target_file
        call_stack      = self._call_stack
        entry_snapshots = self._entry_snapshots

        def _trace(frame, event, arg):
            if event == "call" and frame.f_code.co_filename == target:
                fn   = frame.f_code.co_name
                snap = snapshot_frame(frame)
                call_stack.append({"function": fn, "line": frame.f_lineno,
                                   "locals_at_entry": snap})
                entry_snapshots[fn] = snap
            return _trace

        return _trace

    # ── Public API ────────────────────────────────────────────────────────────

    def run_file(self, file_path) -> Optional[Dict]:
        file_path = Path(file_path).resolve()
        self._target_file = str(file_path)
        self._call_stack.clear()
        self._entry_snapshots.clear()
        self._error_dna = None
        t0 = time.time()

        try:
            source = file_path.read_text(encoding="utf-8")
        except Exception as e:
            print(f"SIMULATOR: Cannot read '{file_path}': {e}")
            return None

        namespace  = {"__name__": "__main__", "__file__": str(file_path)}
        target_dir = str(file_path.parent)
        if target_dir not in sys.path:
            sys.path.insert(0, target_dir)

        sys.settrace(self._make_trace_fn())
        try:
            exec(compile(source, str(file_path), "exec"), namespace)
            sys.settrace(None)
            return None
        except Exception:
            sys.settrace(None)
            exc_type, exc_value, raw_tb = sys.exc_info()
            elapsed = round(time.time() - t0, 4)

            # Prefer deepest frame in target file; fallback to actual crash frame
            tb = raw_tb
            crash_tb, found_target = raw_tb, False
            while tb:
                if tb.tb_frame.f_code.co_filename == str(file_path):
                    crash_tb, found_target = tb, True
                tb = tb.tb_next
            if not found_target:
                tb = raw_tb
                while tb.tb_next:
                    tb = tb.tb_next
                crash_tb = tb

            crash_frame  = crash_tb.tb_frame
            crash_file   = crash_frame.f_code.co_filename
            crash_line   = crash_tb.tb_lineno
            cross_module = (crash_file != str(file_path))
            tb_str       = "".join(tb_module.format_exception(exc_type, exc_value, raw_tb))

            locals_snap = snapshot_frame(crash_frame)
            zero_flags  = [k for k, info in locals_snap.items() if info.get("zero_warning")]
            pattern     = self._detect_pattern(exc_type, exc_value, crash_frame)

            self._error_dna = {
                "timestamp":         datetime.now().isoformat(),
                "duration_s":        elapsed,
                "target_file":       str(file_path),
                "crash_file":        crash_file,
                "cross_module":      cross_module,
                "crash_line":        crash_line,
                "crash_function":    crash_frame.f_code.co_name,
                "error_type":        exc_type.__name__,
                "error_message":     str(exc_value),
                "zero_value_locals": zero_flags,
                "locals_at_crash":   locals_snap,
                "entry_snapshots":   dict(list(self._entry_snapshots.items())[-5:]),
                "call_stack":        self._call_stack[-20:],
                "pattern":           pattern,
                "traceback":         tb_str,
            }

            dna_path = self.log_dir / "error_dna.json"
            dna_path.write_text(json.dumps(self._error_dna, indent=2), encoding="utf-8")
            self._print_summary(self._error_dna)
            return self._error_dna

    def get_error_dna(self) -> Optional[Dict]:
        return self._error_dna

    def _print_summary(self, dna: Dict):
        p = dna["pattern"]
        print(f"\n{'═'*60}")
        print("🔬 SIMULATOR: Error DNA captured")
        print(f"  Target    : {Path(dna['target_file']).name}")
        if dna.get("cross_module"):
            print(f"  Crash in  : {Path(dna['crash_file']).name}  ← imported module")
        print(f"  Function  : {dna['crash_function']}()  @ line {dna['crash_line']}")
        print(f"  Error     : {dna['error_type']} — {dna['error_message']}")
        print(f"  Severity  : {p['severity']}")
        print(f"  Hypothesis: {p['hypothesis']}")
        if dna["zero_value_locals"]:
            print(f"  ⚠ Zero locals : {dna['zero_value_locals']}")
        if p.get("suggested_guard"):
            print("  💊 Guard hint :")
            for ln in p["suggested_guard"].splitlines():
                print(f"       {ln}")
        print(f"  DNA file  : logs/error_dna.json")
        print(f"{'═'*60}\n")


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "test/test.py"
    sim    = NeuralSimulator()
    dna    = sim.run_file(_FRAMEWORK_ROOT / target)
    if dna is None:
        print(f"✅ '{target}' ran clean — no crash detected.")
