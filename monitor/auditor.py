"""
SpineAuditor — thin adapter over RewardEngine for the Orchestrator heal loop.

judge()      → plain float   (backward-compatible)
judge_full() → full dict     (used by run.py to pass breakdown to MutationLogger)
"""

import logging
import sys
from pathlib import Path
from typing import Optional

log = logging.getLogger("NEURAL_SPINE")


class SpineAuditor:

    def __init__(self, context_map: dict = None):
        self.context = context_map or {}
        self._engine = None

    def _get_engine(self):
        if self._engine is not None:
            return self._engine
        try:
            framework_root = str(Path(__file__).resolve().parent.parent)
            if framework_root not in sys.path:
                sys.path.insert(0, framework_root)
            from core.reward import RewardEngine
            self._engine = RewardEngine(context_map=self.context)
        except ImportError as e:
            log.warning(f"AUDITOR: Cannot import RewardEngine ({e}) — using basic scorer.")
        return self._engine

    def judge(
        self,
        original_metadata: dict,
        healed_code:        str,
        expected_output:    Optional[float] = None,
        original_code:      str  = "",
        original_crashed:   bool = True,
        memory_used:        bool = False,
    ) -> float:
        return self.judge_full(
            original_metadata, healed_code, expected_output,
            original_code, original_crashed, memory_used,
        )["total"]

    def judge_full(
        self,
        original_metadata: dict,
        healed_code:        str,
        expected_output:    Optional[float] = None,
        original_code:      str  = "",
        original_crashed:   bool = True,
        memory_used:        bool = False,
    ) -> dict:
        engine = self._get_engine()

        if engine is None:
            total = self._basic_score(original_metadata, healed_code, expected_output)
            grade = "PASS" if total >= 3.0 else ("WARN" if total >= 0.0 else "FAIL")
            return {
                "total": total, "grade": grade, "passed": grade != "FAIL",
                "signals": [], "breakdown": {}, "memory_used": memory_used,
            }

        result = engine.compute(
            original_code    = original_code,
            healed_code      = healed_code,
            expected_output  = expected_output,
            original_crashed = original_crashed,
            memory_used      = memory_used,
        )
        engine.print_report(result)
        return result

    def _basic_score(self, original_metadata, healed_code, expected_output):
        import ast

        reward = 0.0
        try:
            ast.parse(healed_code)
            reward += 2.0
        except SyntaxError as e:
            log.error(f"AUDITOR (basic): SyntaxError — {e}")
            return -10.0

        ns = {}
        try:
            exec(healed_code, ns)
            reward += 1.0
        except Exception as e:
            log.error(f"AUDITOR (basic): Execution error — {e}")
            return -5.0

        if expected_output is not None:
            actual = ns.get("final_result")
            if actual is not None:
                try:
                    mse    = (float(actual) - float(expected_output)) ** 2
                    reward += max(0.0, 1.0 - mse)
                except (TypeError, ValueError):
                    pass

        orig_n = original_metadata.get("node_count", 0)
        if orig_n > 0:
            try:
                heal_n = sum(1 for _ in ast.walk(ast.parse(healed_code)))
                if heal_n < orig_n * 0.6:
                    reward -= 2.0
            except Exception:
                pass

        log.info(f"AUDITOR (basic): reward = {reward:.2f}")
        return reward
