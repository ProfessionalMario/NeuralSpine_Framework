"""
RepairPlanner — pure-logic pre-LLM repair planner.

Loads repair strategies and rule tags from data/repair_strategies.json.
Delegates prompt hint building to core/prompt_builder.plan_hint().
Writes logs/repair_plan.json.

Standalone:
    python -m core.planner                        # reads logs/error_dna.json
    python -m core.planner logs/error_dna.json
"""

import ast
import json
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional

from core import prompt_builder

_FRAMEWORK_ROOT = Path(__file__).resolve().parent.parent
_DATA_FILE      = _FRAMEWORK_ROOT / "data" / "repair_strategies.json"


class RepairPlanner:

    def __init__(self, project_root: Path = None):
        self.project_root   = (project_root or _FRAMEWORK_ROOT).resolve()
        self.log_dir        = self.project_root / "logs"
        self.log_dir.mkdir(exist_ok=True)
        self.context_path   = self.project_root / "context" / "project_summary.json"
        self.foundation_path = self.project_root / "docs" / "foundation.md"

        try:
            data = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
            self._strategies: Dict[str, str] = data.get("strategies", {})
            self._rule_tags:  Dict[str, List[str]] = data.get("rule_tags", {})
        except Exception:
            self._strategies, self._rule_tags = {}, {}

    # ── Loaders ───────────────────────────────────────────────────────────────

    def _load_context_entry(self, file_path_str: str) -> Dict:
        try:
            if self.context_path.exists():
                data        = json.loads(self.context_path.read_text(encoding="utf-8"))
                target_name = Path(file_path_str).name
                for item in data.get("map", []):
                    if Path(item["file"]).name == target_name or item["file"] in file_path_str:
                        return item
        except Exception:
            pass
        return {}

    def _load_foundation_rules(self) -> List[str]:
        if self.foundation_path.exists():
            return [ln.rstrip()
                    for ln in self.foundation_path.read_text(encoding="utf-8").splitlines()
                    if ln.strip()]
        return []

    # ── Source window ─────────────────────────────────────────────────────────

    def _get_source_window(self, file_path: Path, crash_line: int, window: int = 6) -> Dict:
        result = {"lines": [], "crash_line_content": "", "function_source": "", "function_name": ""}
        try:
            source    = file_path.read_text(encoding="utf-8")
            all_lines = source.splitlines()
            lo        = max(0, crash_line - window - 1)
            hi        = min(len(all_lines), crash_line + window)
            result["lines"] = [
                f"{i+lo+1:4d} {'>>>' if i+lo+1 == crash_line else '   '} {all_lines[lo+i]}"
                for i in range(hi - lo)
            ]
            if 0 < crash_line <= len(all_lines):
                result["crash_line_content"] = all_lines[crash_line - 1].strip()
            try:
                tree = ast.parse(source)
                for node in ast.walk(tree):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if node.lineno <= crash_line <= node.end_lineno:
                            result["function_source"] = "\n".join(all_lines[node.lineno-1:node.end_lineno])
                            result["function_name"]   = node.name
                            break
            except Exception:
                pass
        except Exception as e:
            result["lines"] = [f"(could not read source: {e})"]
        return result

    # ── Diagnosis ─────────────────────────────────────────────────────────────

    def _build_diagnosis(self, dna: Dict, ctx_entry: Dict, source_window: Dict) -> Dict:
        pattern    = dna.get("pattern", {})
        error_type = dna.get("error_type", "UnknownError")
        crash_fn   = dna.get("crash_function", "unknown")
        crash_line = dna.get("crash_line", 0)
        zero_locs  = dna.get("zero_value_locals", [])
        suspect    = pattern.get("suspected_variable") or (zero_locs[0] if zero_locs else "value")

        file_intent = ctx_entry.get("intent", "General logic.")
        func_intent = next(
            (v for sig, v in ctx_entry.get("index", {}).items()
             if sig.split("(")[0].strip() == crash_fn),
            file_intent,
        )

        strategy_tpl = self._strategies.get(error_type, self._strategies.get("_default",
            "Investigate line {crash_line} in '{crash_fn}' and apply a targeted fix."))
        strategy = strategy_tpl.format(crash_line=crash_line, crash_fn=crash_fn, suspect=suspect)

        steps = [
            f"Open {Path(dna.get('target_file', 'file')).name} and locate '{crash_fn}()'.",
            f"Examine line {crash_line}: `{source_window.get('crash_line_content', '')}`",
        ]
        if zero_locs:
            steps.append(f"Zero-value locals detected: {zero_locs} — validate before use.")
        if pattern.get("suggested_guard"):
            steps.append("Apply the suggested guard:\n"
                         + "\n".join(f"    {l}" for l in pattern["suggested_guard"].splitlines()))
        steps.append(strategy)
        steps.append("Run ast.parse() on the patched file to confirm syntax is valid.")

        return {
            "error_type":         error_type,
            "severity":           pattern.get("severity", "UNKNOWN"),
            "hypothesis":         pattern.get("hypothesis", "Unknown error."),
            "file_intent":        file_intent,
            "function_intent":    func_intent,
            "crash_function":     crash_fn,
            "crash_line":         crash_line,
            "crash_line_content": source_window.get("crash_line_content", ""),
            "zero_value_locals":  zero_locs,
            "suggested_guard":    pattern.get("suggested_guard"),
            "repair_strategy":    strategy,
            "repair_steps":       steps,
        }

    def _match_rules(self, error_type: str, all_rules: List[str]) -> List[str]:
        tags    = self._rule_tags.get(error_type, [error_type.lower()])
        matched = []
        for line in all_rules:
            if line.strip() and not line.strip().startswith("#"):
                if any(tag in line.lower() for tag in tags) and line not in matched:
                    matched.append(line.strip())
            if len(matched) >= 8:
                break
        return matched

    # ── Public API ────────────────────────────────────────────────────────────

    def plan(self, error_dna: Dict) -> Dict:
        target_file = Path(error_dna.get("target_file", ""))
        crash_line  = error_dna.get("crash_line", 0)

        ctx_entry  = self._load_context_entry(str(target_file))
        foundation = self._load_foundation_rules()
        src_window = self._get_source_window(target_file, crash_line)
        diagnosis  = self._build_diagnosis(error_dna, ctx_entry, src_window)
        matched    = self._match_rules(error_dna.get("error_type", ""), foundation)
        hint       = prompt_builder.plan_hint(diagnosis, matched, src_window)
        node_count = sum(1 for _ in ast.walk(ast.parse(target_file.read_text(encoding="utf-8"))))  \
                     if target_file.exists() else 0

        plan = {
            "timestamp":                datetime.now().isoformat(),
            "target_file":              str(target_file),
            "original_node_count":      node_count,
            "diagnosis":                diagnosis,
            "source_window":            src_window,
            "matched_foundation_rules": matched,
            "prompt_hint":              hint,
        }
        (self.log_dir / "repair_plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
        self._print_summary(plan)
        return plan

    def plan_from_file(self, dna_path: str = None) -> Optional[Dict]:
        path = Path(dna_path) if dna_path else self.log_dir / "error_dna.json"
        if not path.exists():
            print(f"  PLANNER: DNA file not found at {path}")
            return None
        return self.plan(json.loads(path.read_text(encoding="utf-8")))

    def _print_summary(self, plan: Dict):
        d = plan["diagnosis"]
        print(f"\n{'─'*60}")
        print("📋 PLANNER: Repair plan generated")
        print(f"  Error     : {d['error_type']}  [{d['severity']}]")
        print(f"  Function  : {d['crash_function']}()  @ line {d['crash_line']}")
        print(f"  Hypothesis: {d['hypothesis']}")
        preview = d["repair_strategy"][:90] + ("..." if len(d["repair_strategy"]) > 90 else "")
        print(f"  Strategy  : {preview}")
        print(f"  Rules hit : {len(plan['matched_foundation_rules'])} foundation rules matched")
        print(f"  Plan file : logs/repair_plan.json")
        print(f"{'─'*60}\n")


if __name__ == "__main__":
    import sys
    dna_arg = sys.argv[1] if len(sys.argv) > 1 else None
    result  = RepairPlanner().plan_from_file(dna_arg)
    if result:
        print("\n── Prompt hint preview (first 1000 chars) ──")
        print(result["prompt_hint"][:1000])
