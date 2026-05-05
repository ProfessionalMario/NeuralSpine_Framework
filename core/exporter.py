"""
Exporter — training data export for NeuralSpine MutationLogger.

Extracted from mutations.py to keep that module under 200 lines.
Converts mutations.jsonl records into instruction/input/output
fine-tuning format (Alpaca / LLaMA-Factory / Axolotl compatible).

Standalone:
    python -m core.exporter               # export all
    python -m core.exporter --pass        # PASS-only records
"""

import json
import sys
from pathlib import Path
from typing import List, Dict, Optional

_FRAMEWORK_ROOT = Path(__file__).resolve().parent.parent


def export_training_data(
    mutations_path: Path,
    output_path:    Path,
    grade_filter:   Optional[str] = None,
) -> int:
    """
    Converts mutations.jsonl → training_data.jsonl.

    Returns the number of records written.
    """
    if not mutations_path.exists():
        print("EXPORTER: Nothing to export — no cycles recorded yet.")
        return 0

    records: List[Dict] = []
    with open(mutations_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    pass

    if grade_filter:
        records = [r for r in records if r.get("reward_grade") == grade_filter]

    if not records:
        print(f"EXPORTER: No records match filter '{grade_filter}'.")
        return 0

    count = 0
    with open(output_path, "w", encoding="utf-8") as f:
        for rec in records:
            error_type     = rec.get("error_type", "Unknown")
            error_message  = rec.get("error_message", "")
            crash_function = rec.get("crash_function", "")
            hypothesis     = rec.get("hypothesis", "")
            strategy       = rec.get("repair_strategy", "")
            rules          = rec.get("foundation_rules_applied", [])
            mem_used       = rec.get("memory_used", False)

            rules_block = (
                "\n\nApplicable rules:\n" + "\n".join(f"  - {r}" for r in rules[:5])
                if rules else ""
            )
            mem_note = (
                "\n\nNote: Fix generated with a memory hint from a prior successful repair."
                if mem_used else ""
            )

            instruction = (
                f"Fix the following Python code.\n\n"
                f"Error type     : {error_type}\n"
                f"Error message  : {error_message}\n"
                f"Crash function : {crash_function}()\n"
                f"Hypothesis     : {hypothesis}\n"
                f"Strategy       : {strategy}"
                f"{rules_block}{mem_note}\n\n"
                f"Return the COMPLETE corrected file inside triple backticks."
            )

            f.write(json.dumps({
                "instruction": instruction,
                "input":       rec.get("original_code", ""),
                "output":      f"```python\n{rec.get('fix_code', '')}\n```",
                "_meta": {
                    "reward_total": rec.get("reward_total"),
                    "reward_grade": rec.get("reward_grade"),
                    "error_type":   error_type,
                    "memory_used":  mem_used,
                    "timestamp":    rec.get("timestamp"),
                },
            }) + "\n")
            count += 1

    print(f"EXPORTER: {count} records → {output_path}")
    return count


if __name__ == "__main__":
    root     = _FRAMEWORK_ROOT
    log_dir  = root / "logs"
    grade    = None
    for g in ("PASS", "WARN", "FAIL"):
        if f"--{g.lower()}" in sys.argv:
            grade = g
    n = export_training_data(
        mutations_path = log_dir / "mutations.jsonl",
        output_path    = log_dir / "training_data.jsonl",
        grade_filter   = grade,
    )
    if n:
        print(f"Training data → logs/training_data.jsonl ({n} records).")
    else:
        print("Run the framework on broken scripts first to generate data.")
