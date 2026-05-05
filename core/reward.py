"""
RewardEngine — multi-signal reward system for NeuralSpine.

Each heal attempt is scored across 8 independent signals.
The composite total determines whether the fix is accepted.

Signals
-------
  syntax          +2.0 / -10.0  — ast.parse() must pass (hard gate)
  execution       +1.0 /  -5.0  — exec() in sandbox must not raise
  ghost_pass      +1.0 /  -1.0  — target function must be callable
  structure       +0.0 /  -2.0  — must preserve >= 60% of AST nodes
  import_safety   +0.0 /  -3.0  per new unauthorized top-level import
  semantic        +1.0 /  +0.0  — 'final_result' matches expected (MSE)
  crash_fix       +2.0 /  +0.0  — bonus: original crashed, fix doesn't
  memory_usage    +1.5 /  -0.5  — RLHF: memory hint used and outcome tracked

Grade thresholds
----------------
  PASS  total >=  3.0
  WARN  total >=  0.0
  FAIL  total <   0.0
"""

import ast
import logging
from typing import Any, Dict, List, Optional

log = logging.getLogger("NEURAL_SPINE")


def _signal(name: str, score: float, max_score: float, passed: bool, detail: str) -> Dict:
    return {
        "name":      name,
        "score":     round(score, 3),
        "max_score": max_score,
        "passed":    passed,
        "detail":    detail,
    }


def _syntax_reward(healed_code: str) -> Dict:
    try:
        ast.parse(healed_code)
        return _signal("syntax", 2.0, 2.0, True, "Syntax valid — ast.parse() passed.")
    except SyntaxError as e:
        return _signal("syntax", -10.0, 2.0, False, f"SyntaxError: line {e.lineno} — {e.msg}")


def _execution_reward(healed_code: str, sandbox: dict) -> Dict:
    try:
        exec(healed_code, sandbox)
        return _signal("execution", 1.0, 1.0, True, "Code executed without raising.")
    except Exception as e:
        return _signal("execution", -5.0, 1.0, False, f"{type(e).__name__}: {e}")


def _ghost_pass_reward(sandbox: dict, target_func: Optional[str]) -> Dict:
    if not target_func:
        return _signal("ghost_pass", 0.0, 1.0, False, "No target function in context map.")
    func = sandbox.get(target_func)
    if callable(func):
        return _signal("ghost_pass", 1.0, 1.0, True, f"'{target_func}' is callable in sandbox.")
    if func is not None:
        return _signal("ghost_pass", -1.0, 1.0, False, f"'{target_func}' exists but not callable.")
    return _signal("ghost_pass", -0.5, 1.0, False, f"'{target_func}' not found in sandbox namespace.")


def _structure_reward(original_code: str, healed_code: str) -> Dict:
    def count(src):
        try:
            return sum(1 for _ in ast.walk(ast.parse(src)))
        except Exception:
            return 0

    orig_n = count(original_code)
    heal_n = count(healed_code)

    if orig_n == 0:
        return _signal("structure", 0.0, 0.0, True, "Original had no AST nodes — skipping.")

    ratio = heal_n / orig_n
    if ratio < 0.6:
        detail = (
            f"Mass deletion: original={orig_n} nodes, healed={heal_n} "
            f"({ratio:.0%} preserved — below 60% threshold)."
        )
        return _signal("structure", -2.0, 0.0, False, detail)

    return _signal("structure", 0.0, 0.0, True,
                   f"Structure preserved: {orig_n} → {heal_n} ({ratio:.0%}).")


def _import_safety_reward(original_code: str, healed_code: str) -> Dict:
    def get_top_imports(src: str) -> set:
        try:
            tree  = ast.parse(src)
            found = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        found.add(alias.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom) and node.module:
                    found.add(node.module.split(".")[0])
            return found
        except Exception:
            return set()

    orig_imports = get_top_imports(original_code)
    heal_imports = get_top_imports(healed_code)
    new_imports  = heal_imports - orig_imports

    if new_imports:
        penalty = -3.0 * len(new_imports)
        return _signal("import_safety", penalty, 0.0, False,
                       f"Unauthorized imports: {sorted(new_imports)}. Penalty: {penalty:.1f}.")

    return _signal("import_safety", 0.0, 0.0, True, "No unauthorized imports added.")


def _semantic_reward(sandbox: dict, expected_output: Optional[float]) -> Dict:
    if expected_output is None:
        return _signal("semantic", 0.0, 1.0, False, "No expected_output — skipping.")

    actual = sandbox.get("final_result")
    if actual is None:
        return _signal("semantic", 0.0, 1.0, False,
                       "'final_result' not set in sandbox — cannot verify.")
    try:
        err   = abs(float(actual) - float(expected_output))
        mse   = err ** 2
        bonus = max(0.0, 1.0 - mse)
        return _signal("semantic", bonus, 1.0, bonus > 0,
                       f"actual={actual}, expected={expected_output}, MSE={mse:.4f}")
    except (TypeError, ValueError) as e:
        return _signal("semantic", 0.0, 1.0, False, f"Cannot compare final_result: {e}")


def _crash_fix_reward(original_crashed: bool, sandbox_raised: bool) -> Dict:
    if original_crashed and not sandbox_raised:
        return _signal("crash_fix", 2.0, 2.0, True,
                       "Original crashed; healed code ran cleanly — crash resolved.")
    if not original_crashed:
        return _signal("crash_fix", 0.0, 2.0, True, "Original did not crash — bonus N/A.")
    return _signal("crash_fix", 0.0, 2.0, False,
                   "Original crashed and healed code still raises — not resolved.")


def _memory_usage_reward(memory_used: bool, fix_succeeded: bool) -> Dict:
    if not memory_used:
        return _signal("memory_usage", 0.0, 1.5, True, "No memory hint used — neutral.")
    if fix_succeeded:
        return _signal("memory_usage", 1.5, 1.5, True,
                       "Memory hint used and fix succeeded — RLHF positive.")
    return _signal("memory_usage", -0.5, 1.5, False,
                   "Memory hint used but fix failed — RLHF negative.")


class RewardEngine:
    PASS_THRESHOLD = 3.0
    WARN_THRESHOLD = 0.0

    def __init__(self, context_map: dict = None):
        self.context_map = context_map or {}

    def _get_target_function(self) -> Optional[str]:
        try:
            for item in self.context_map.get("map", []):
                index = item.get("index", {})
                if index:
                    sig = next(iter(index))
                    return sig.split("(")[0].strip()
        except Exception:
            pass
        return None

    def compute(
        self,
        original_code:      str,
        healed_code:        str,
        expected_output:    Optional[float] = None,
        original_crashed:   bool = True,
        memory_used:        bool = False,
        memory_hint_worked: bool = False,
    ) -> Dict:
        signals:       List[Dict]    = []
        sandbox:       Dict[str, Any] = {}
        sandbox_raised = False

        syn = _syntax_reward(healed_code)
        signals.append(syn)
        if not syn["passed"]:
            return self._build_result(signals, sandbox_raised, original_crashed,
                                      original_code, healed_code, expected_output,
                                      memory_used, False)

        exe = _execution_reward(healed_code, sandbox)
        signals.append(exe)
        if not exe["passed"]:
            sandbox_raised = True

        signals.append(_ghost_pass_reward(sandbox, self._get_target_function()))
        signals.append(_structure_reward(original_code, healed_code))
        signals.append(_import_safety_reward(original_code, healed_code))
        signals.append(_semantic_reward(sandbox, expected_output))
        signals.append(_crash_fix_reward(original_crashed, sandbox_raised))

        fix_succeeded = not sandbox_raised
        signals.append(_memory_usage_reward(memory_used, memory_hint_worked or fix_succeeded))

        return self._build_result(signals, sandbox_raised, original_crashed,
                                  original_code, healed_code, expected_output,
                                  memory_used, fix_succeeded)

    def _build_result(
        self, signals, sandbox_raised, original_crashed,
        original_code, healed_code, expected_output,
        memory_used=False, fix_succeeded=False,
    ) -> Dict:
        total = round(sum(s["score"] for s in signals), 3)
        grade = (
            "PASS" if total >= self.PASS_THRESHOLD else
            "WARN" if total >= self.WARN_THRESHOLD else
            "FAIL"
        )
        breakdown = {s["name"]: s["score"] for s in signals}
        log.info(
            f"REWARD: total={total:.2f} [{grade}] — "
            + ", ".join(f"{s['name']}={s['score']:+.1f}" for s in signals)
        )
        return {
            "total":       total,
            "grade":       grade,
            "passed":      grade != "FAIL",
            "signals":     signals,
            "breakdown":   breakdown,
            "memory_used": memory_used,
        }

    def print_report(self, result: Dict):
        grade_icon = {"PASS": "✅", "WARN": "⚠️ ", "FAIL": "❌"}.get(result["grade"], "?")
        print(f"\n{'─'*55}")
        print(f"⚖️  REWARD ENGINE  {grade_icon} {result['grade']}  total={result['total']:+.2f}")
        print(f"{'─'*55}")
        for s in result["signals"]:
            icon = "✓" if s["passed"] else "✗"
            bar  = f"{s['score']:+.1f} / {s['max_score']:+.1f}"
            print(f"  {icon}  {s['name']:<15}  {bar:>12}   {s['detail'][:60]}")
        if result.get("memory_used"):
            print("  ★  Memory hint was active for this heal attempt.")
        print(f"{'─'*55}\n")
