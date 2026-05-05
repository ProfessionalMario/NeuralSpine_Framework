"""
MemoryIndex — long-term pattern memory for NeuralSpine.

Reads mutations.jsonl and indexes past heal cycles by error signature
(error_type + crash_function). On a new crash, injects the proven fix
strategy as a hint into the repair prompt.

RLHF integration:
  - memory_used=True   → +1.5 reward bonus when fix succeeds
  - memory_used=False  → no change
  - memory_failed=True → -0.5 penalty when past hint was tried but failed
"""

import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_MAX_HINT_CHARS = 600
_FRAMEWORK_ROOT = Path(__file__).resolve().parent.parent


class MemoryIndex:

    def __init__(self, project_root: Path = None):
        self.project_root  = (project_root or _FRAMEWORK_ROOT).resolve()
        self.mutations_path = self.project_root / "logs" / "mutations.jsonl"
        self._index: Dict[str, List[Dict]] = {}
        self._loaded = False

    def _signature(self, error_type: str, crash_function: str) -> str:
        return f"{error_type}::{crash_function}"

    def load(self):
        self._index = {}
        if not self.mutations_path.exists():
            self._loaded = True
            return

        with open(self.mutations_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    et  = rec.get("error_type", "")
                    fn  = rec.get("crash_function", "")
                    if not et or not fn:
                        continue
                    sig = self._signature(et, fn)
                    self._index.setdefault(sig, []).append(rec)
                except (json.JSONDecodeError, KeyError):
                    pass

        self._loaded = True

    def lookup(self, error_type: str, crash_function: str) -> Optional[Dict]:
        if not self._loaded:
            self.load()
        sig     = self._signature(error_type, crash_function)
        records = self._index.get(sig, [])
        if not records:
            return None
        passed = [r for r in records if r.get("reward_grade") == "PASS"]
        pool   = passed if passed else [r for r in records if r.get("reward_grade") == "WARN"]
        if not pool:
            return None
        return max(pool, key=lambda r: r.get("reward_total", 0.0))

    def build_hint(self, error_type: str, crash_function: str) -> Tuple[Optional[str], bool]:
        record = self.lookup(error_type, crash_function)
        if not record:
            return None, False

        grade     = record.get("reward_grade", "?")
        score     = record.get("reward_total", 0.0)
        strategy  = record.get("repair_strategy", "")
        hypothesis = record.get("hypothesis", "")
        rules     = record.get("foundation_rules_applied", [])[:3]

        lines = [
            "### MEMORY HINT  (proven fix from past heal — high confidence)",
            f"Past grade     : {grade}  (reward {score:+.2f})",
            f"Past hypothesis: {hypothesis}",
        ]
        if strategy:
            lines.append(f"Past strategy  : {strategy[:200]}")
        if rules:
            lines.append("Past rules used:")
            for r in rules:
                lines.append(f"  • {r[:100]}")
        lines.append("Apply the same pattern adapted to the current code.")

        hint = "\n".join(lines)
        if len(hint) > _MAX_HINT_CHARS:
            hint = hint[:_MAX_HINT_CHARS] + "\n  [hint truncated — see mutations.jsonl]"

        return hint, True

    def stats(self) -> Dict:
        if not self._loaded:
            self.load()
        total = sum(len(v) for v in self._index.values())
        return {
            "indexed_signatures": len(self._index),
            "total_records":      total,
            "top_signatures":     sorted(
                self._index.items(), key=lambda x: len(x[1]), reverse=True
            )[:5],
        }


memory_index = MemoryIndex()
