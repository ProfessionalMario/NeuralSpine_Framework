"""
ContextCompressor — hierarchical map-reduce context summarizer.

Converts a full project_map (from ContextStream) into a token-safe
block for LLM injection. Strategy:

  Crash file  → verbatim crash zone (±15 lines) + function source
  Same file   → chunked summaries (function-level one-liners)
  Other files → module-level one-liner intent only

Token budget: MAX_CONTEXT_CHARS (2000 chars total).
"""

import json
from pathlib import Path
from typing import Dict, List, Optional

_FRAMEWORK_ROOT  = Path(__file__).resolve().parent.parent
MAX_CONTEXT_CHARS = 2000
CRASH_ZONE_LINES  = 15


class ContextCompressor:

    def __init__(self, project_root: Path = None):
        self.project_root = (project_root or _FRAMEWORK_ROOT).resolve()
        self.context_path = self.project_root / "context" / "project_summary.json"

    def _load_project_map(self) -> Dict:
        if self.context_path.exists():
            try:
                return json.loads(self.context_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _crash_zone(self, file_path: Path, crash_line: int) -> str:
        try:
            lines = file_path.read_text(encoding="utf-8").splitlines()
            lo    = max(0, crash_line - CRASH_ZONE_LINES - 1)
            hi    = min(len(lines), crash_line + CRASH_ZONE_LINES)
            annotated = []
            for i, ln in enumerate(lines[lo:hi], start=lo + 1):
                marker = ">>>" if i == crash_line else "   "
                annotated.append(f"{i:4d} {marker} {ln}")
            return "\n".join(annotated)
        except Exception as e:
            return f"(could not read crash zone: {e})"

    def _chunk_summaries(self, context_entry: Dict) -> List[str]:
        summaries = []
        intent = context_entry.get("intent", "")
        if intent:
            summaries.append(f"[file] {intent}")
        for sig, fn_intent in list(context_entry.get("index", {}).items())[:8]:
            summaries.append(f"[fn] {sig[:50]} → {fn_intent[:80]}")
        for cls_name, cls_data in list(context_entry.get("classes", {}).items())[:4]:
            cls_intent = cls_data.get("intent", "") if isinstance(cls_data, dict) else ""
            if cls_intent:
                summaries.append(f"[class] {cls_name} → {cls_intent[:80]}")
        return summaries

    def _find_context_entry(self, project_map: Dict, file_path: Path) -> Dict:
        target_name = file_path.name
        for item in project_map.get("map", []):
            if (
                Path(item["file"]).name == target_name
                or item["file"] in str(file_path)
            ):
                return item
        return {}

    def _other_file_summaries(self, project_map: Dict, exclude_file: Path) -> List[str]:
        summaries = []
        for item in project_map.get("map", []):
            if Path(item["file"]).name == exclude_file.name:
                continue
            intent = item.get("intent", "")
            if intent:
                summaries.append(f"  {item['file']}: {intent[:100]}")
        return summaries

    def compress(
        self,
        crash_file:  Path,
        crash_line:  int,
        project_map: Optional[Dict] = None,
    ) -> str:
        if project_map is None:
            project_map = self._load_project_map()

        context_entry = self._find_context_entry(project_map, crash_file)
        parts: List[str] = []

        zone = self._crash_zone(crash_file, crash_line)
        parts.append(f"### CRASH FILE CONTEXT  ({crash_file.name})")
        parts.append(zone)

        chunks = self._chunk_summaries(context_entry)
        if chunks:
            parts.append(f"\n### {crash_file.name} — FUNCTION MAP")
            parts.extend(chunks)

        others = self._other_file_summaries(project_map, crash_file)
        if others:
            parts.append("\n### OTHER PROJECT FILES  (summaries only)")
            for line in others:
                block = "\n".join(parts + [line])
                if len(block) > MAX_CONTEXT_CHARS:
                    parts.append("  ... [remaining files omitted — budget cap]")
                    break
                parts.append(line)

        result = "\n".join(parts)
        if len(result) > MAX_CONTEXT_CHARS + 200:
            result = result[:MAX_CONTEXT_CHARS] + "\n... [context truncated]"
        return result

    def compress_for_build(self, project_map: Optional[Dict] = None) -> str:
        if project_map is None:
            project_map = self._load_project_map()
        lines = ["### PROJECT CONTEXT"]
        for item in project_map.get("map", []):
            intent = item.get("intent", "")
            if intent:
                lines.append(f"  {item['file']}: {intent[:120]}")
            if len("\n".join(lines)) > MAX_CONTEXT_CHARS:
                lines.append("  ... [truncated]")
                break
        return "\n".join(lines)


context_compressor = ContextCompressor()
