"""
MutationLogger — heal-cycle recorder and training data exporter.

Every successful fix appends one record to logs/mutations.jsonl containing:
  - original (broken) code
  - error DNA summary (type, message, hypothesis, crash location)
  - planner diagnosis and repair strategy
  - fix code that was applied
  - full reward signal breakdown
  - foundation rules that were matched
  - memory_used flag (for RLHF tracking)

Training data export is delegated to core/exporter.py.

Standalone:
    python -m core.mutations          # show stats + export
    python -m core.mutations --stats  # stats only
    python -m core.mutations --export # export only
"""

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List

_FRAMEWORK_ROOT = Path(__file__).resolve().parent.parent


class MutationLogger:

    def __init__(self, project_root: Path = None):
        self.project_root   = (project_root or _FRAMEWORK_ROOT).resolve()
        self.log_dir        = self.project_root / "logs"
        self.log_dir.mkdir(exist_ok=True)
        self.mutations_path = self.log_dir / "mutations.jsonl"
        self.training_path  = self.log_dir / "training_data.jsonl"

    # ── Recording ─────────────────────────────────────────────────────────────

    def record_cycle(
        self,
        original_code:  str,
        error_dna_dict: Dict,
        repair_plan:    Dict,
        fix_code:       str,
        reward_result:  Dict,
        attempt:        int  = 1,
        memory_used:    bool = False,
    ) -> Dict:
        pattern = error_dna_dict.get("pattern", {})
        diag    = repair_plan.get("diagnosis", {})
        record  = {
            "timestamp":                datetime.now().isoformat(),
            "attempt":                  attempt,
            "error_type":               error_dna_dict.get("error_type", "Unknown"),
            "error_message":            error_dna_dict.get("error_message", ""),
            "crash_function":           error_dna_dict.get("crash_function", ""),
            "crash_line":               error_dna_dict.get("crash_line", 0),
            "hypothesis":               pattern.get("hypothesis", ""),
            "severity":                 pattern.get("severity", "UNKNOWN"),
            "file_intent":              diag.get("file_intent", ""),
            "function_intent":          diag.get("function_intent", ""),
            "repair_strategy":          diag.get("repair_strategy", ""),
            "foundation_rules_applied": repair_plan.get("matched_foundation_rules", []),
            "original_code":            original_code,
            "fix_code":                 fix_code,
            "reward_total":             reward_result.get("total", 0.0),
            "reward_grade":             reward_result.get("grade", "UNKNOWN"),
            "reward_breakdown":         reward_result.get("breakdown", {}),
            "memory_used":              memory_used,
        }
        with open(self.mutations_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
        mem_tag = " [MEM]" if memory_used else ""
        print(f"MUTATIONS: Cycle recorded — {record['error_type']} "
              f"[{record['reward_grade']} {record['reward_total']:+.2f}]{mem_tag} "
              f"→ {self.mutations_path.name}")
        return record

    # ── Loading ───────────────────────────────────────────────────────────────

    def load_all(self) -> List[Dict]:
        if not self.mutations_path.exists():
            return []
        records = []
        with open(self.mutations_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        records.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
        return records

    # ── Stats ─────────────────────────────────────────────────────────────────

    def get_stats(self) -> Dict:
        records = self.load_all()
        if not records:
            return {"total_cycles": 0}
        total    = len(records)
        passed   = [r for r in records if r.get("reward_grade") == "PASS"]
        warned   = [r for r in records if r.get("reward_grade") == "WARN"]
        failed   = [r for r in records if r.get("reward_grade") == "FAIL"]
        rewards  = [r.get("reward_total", 0.0) for r in records]
        mem_hits = [r for r in records if r.get("memory_used")]
        error_counts: Dict[str, int] = {}
        for r in records:
            et = r.get("error_type", "Unknown")
            error_counts[et] = error_counts.get(et, 0) + 1
        rule_counts: Dict[str, int] = {}
        for r in records:
            for rule in r.get("foundation_rules_applied", []):
                rule_counts[rule] = rule_counts.get(rule, 0) + 1
        return {
            "total_cycles":       total,
            "pass_count":         len(passed),
            "warn_count":         len(warned),
            "fail_count":         len(failed),
            "success_rate":       round(len(passed) / total, 3),
            "avg_reward":         round(sum(rewards) / total, 3),
            "max_reward":         round(max(rewards), 3),
            "min_reward":         round(min(rewards), 3),
            "memory_assisted":    len(mem_hits),
            "memory_assist_rate": round(len(mem_hits) / total, 3),
            "error_type_dist":    dict(sorted(error_counts.items(),
                                              key=lambda x: x[1], reverse=True)),
            "top_rules":          [{"rule": r, "count": c}
                                   for r, c in sorted(rule_counts.items(),
                                                      key=lambda x: x[1], reverse=True)[:5]],
        }

    def print_stats(self):
        stats = self.get_stats()
        if stats["total_cycles"] == 0:
            print("  MUTATIONS: No cycles recorded yet.")
            return
        print(f"\n{'═'*60}")
        print("📊 MUTATION STATS")
        print(f"{'═'*60}")
        print(f"  Total cycles      : {stats['total_cycles']}")
        print(f"  PASS              : {stats['pass_count']}  ({stats['success_rate']:.0%})")
        print(f"  WARN              : {stats['warn_count']}")
        print(f"  FAIL              : {stats['fail_count']}")
        print(f"  Avg reward        : {stats['avg_reward']:+.2f}")
        print(f"  Max / Min         : {stats['max_reward']:+.2f} / {stats['min_reward']:+.2f}")
        print(f"  Memory-assisted   : {stats['memory_assisted']}  ({stats['memory_assist_rate']:.0%})")
        print(f"\n  Error type distribution:")
        for et, count in stats["error_type_dist"].items():
            bar = "█" * min(count, 20)
            print(f"    {et:<25} {bar} ({count})")
        if stats["top_rules"]:
            print(f"\n  Most-triggered foundation rules:")
            for entry in stats["top_rules"]:
                print(f"    [{entry['count']}x]  {entry['rule'][:70]}")
        print(f"{'═'*60}\n")

    # ── Training data export (delegated to core/exporter.py) ──────────────────

    def export_training_data(self, output_path=None, grade_filter=None) -> int:
        from core.exporter import export_training_data as _export
        return _export(
            mutations_path=self.mutations_path,
            output_path=Path(output_path) if output_path else self.training_path,
            grade_filter=grade_filter,
        )


mutation_logger = MutationLogger()


if __name__ == "__main__":
    logger = MutationLogger(project_root=_FRAMEWORK_ROOT)
    args   = set(sys.argv[1:])
    if "--export" in args:
        grade = next((g for g in ("PASS", "WARN", "FAIL") if f"--{g.lower()}" in args), None)
        n     = logger.export_training_data(grade_filter=grade)
        if n:
            print(f"Training data → logs/training_data.jsonl ({n} records).")
    elif "--stats" in args:
        logger.print_stats()
    else:
        logger.print_stats()
        n = logger.export_training_data()
        if n:
            print(f"\nTraining data → logs/training_data.jsonl ({n} records).")
        else:
            print("\nRun the framework on broken scripts first to generate data.")
