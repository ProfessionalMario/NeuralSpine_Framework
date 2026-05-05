"""
ProjectBuilder — LLM-driven project scaffolder.

Loads project type templates and keyword maps from data/project_templates.json.
Delegates per-file LLM prompt construction to core/prompt_builder.build_file_prompt().

Output: projects/<name>/ — one level above the framework root.

Standalone:
    python -m core.builder "a flask REST API with user auth and SQLite"
    python -m core.builder "a CLI tool" --output my_tool
"""

import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

from core import prompt_builder as _pb

_FRAMEWORK_ROOT      = Path(__file__).resolve().parent.parent
_DATA_FILE           = _FRAMEWORK_ROOT / "data" / "project_templates.json"
_DEFAULT_OUTPUT_BASE = _FRAMEWORK_ROOT.parent / "projects"


class ProjectBuilder:

    def __init__(
        self,
        project_root:  Path = None,
        llm_callable:  Optional[Callable[[str], str]] = None,
        output_base:   Path = None,
    ):
        self.project_root = (project_root or _FRAMEWORK_ROOT).resolve()
        self.llm_callable = llm_callable
        self.output_base  = (output_base or _DEFAULT_OUTPUT_BASE).resolve()
        self.log_dir      = self.project_root / "logs"
        self.log_dir.mkdir(exist_ok=True)
        self._prompt_dir  = self.log_dir / "build_prompts"
        self._prompt_dir.mkdir(exist_ok=True)

        try:
            data                = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
            self._templates:    Dict = data.get("templates", {})
            self._type_keywords: Dict = data.get("type_keywords", {})
        except Exception:
            self._templates, self._type_keywords = {}, {}

        mode = "LLM CONNECTED" if llm_callable else "STUB MODE — prompts → logs/build_prompts/"
        print(f"BUILDER: {mode}")

    # ── Type detection + plan ─────────────────────────────────────────────────

    def detect_type(self, description: str) -> str:
        desc_lower = description.lower()
        scores = {t: sum(1 for kw in kws if kw in desc_lower)
                  for t, kws in self._type_keywords.items()}
        best = max(scores, key=lambda k: scores[k]) if scores else "script"
        return best if scores.get(best, 0) > 0 else "script"

    def _derive_name(self, description: str) -> str:
        words = re.sub(r"[^a-z0-9 ]", "", description.lower()).split()[:5]
        return "_".join(w for w in words if w) or "my_project"

    def plan(self, description: str) -> Dict:
        ptype    = self.detect_type(description)
        template = self._templates.get(ptype, self._templates.get("script", {}))
        return {
            "project_name": self._derive_name(description),
            "project_type": ptype,
            "type_label":   template.get("label", ptype),
            "description":  description,
            "files":        template.get("files", []),
            "file_count":   len(template.get("files", [])),
            "timestamp":    datetime.now().isoformat(),
        }

    def print_plan(self, plan: Dict):
        print(f"\n{'═'*60}")
        print(f"📐 BUILD PLAN  —  {plan['type_label']}")
        print(f"   Project : {plan['project_name']}")
        print(f"   Files   : {plan['file_count']}")
        print(f"{'═'*60}")
        for i, f in enumerate(plan["files"], 1):
            deps = ", ".join(f["context_files"]) if f.get("context_files") else "none"
            print(f"  {i}. {f['path']}")
            print(f"     Role : {f['role'][:80]}")
            print(f"     Deps : {deps}")
        print(f"{'═'*60}\n")

    # ── LLM call ─────────────────────────────────────────────────────────────

    def _call_llm(self, prompt: str, rel_path: str) -> Optional[str]:
        if self.llm_callable:
            try:
                raw = self.llm_callable(prompt)
                m   = re.search(r"```(?:python)?\s*(.*?)\s*```", raw, re.DOTALL)
                return m.group(1).strip() if m else raw.strip()
            except Exception as e:
                print(f"  BUILDER: LLM call failed for {rel_path}: {e}")
                return None

        safe     = re.sub(r"[/\\]", "_", rel_path)
        out_path = self._prompt_dir / f"{safe}.txt"
        out_path.write_text(prompt, encoding="utf-8")
        print(f"  STUB: Prompt → {out_path.relative_to(self.project_root)}")
        return None

    # ── Build ─────────────────────────────────────────────────────────────────

    def build(self, description: str, output_name: str = None,
              output_base: Path = None) -> Dict:
        plan = self.plan(description)
        if output_name:
            plan["project_name"] = output_name

        base    = (output_base or self.output_base).resolve()
        out_dir = base / plan["project_name"]
        out_dir.mkdir(parents=True, exist_ok=True)
        self.print_plan(plan)

        generated:    Dict[str, str] = {}
        files_written: List[str]     = []
        stub_prompts:  List[str]     = []

        for file_spec in plan["files"]:
            rel_path = file_spec["path"]
            print(f"  Generating  {rel_path} ...", end="", flush=True)

            prompt  = _pb.build_file_prompt(plan, file_spec, generated)
            content = self._call_llm(prompt, rel_path)

            if content:
                abs_path = out_dir / rel_path
                abs_path.parent.mkdir(parents=True, exist_ok=True)
                abs_path.write_text(content, encoding="utf-8")
                generated[rel_path] = content
                files_written.append(str(abs_path))
                print(f"  ✓  ({len(content)} chars)")
            else:
                safe_name = re.sub(r"[/\\]", "_", rel_path)
                stub_prompts.append(str(self._prompt_dir / f"{safe_name}.txt"))
                print("  (stub saved)")

        (out_dir / "build_plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")

        print(f"\n{'─'*60}")
        if files_written:
            print(f"✅ PROJECT BUILT → {out_dir}")
            for f in files_written:
                print(f"   {f}")
        else:
            print("📄 STUB MODE — prompts saved to logs/build_prompts/")
        print(f"{'─'*60}\n")

        return {"project_name": plan["project_name"], "project_type": plan["project_type"],
                "output_dir": str(out_dir), "files_written": files_written,
                "stub_prompts": stub_prompts, "plan": plan}

    @staticmethod
    def list_types():
        try:
            data = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
            for k, v in data.get("templates", {}).items():
                files = ", ".join(f["path"] for f in v.get("files", []))
                print(f"  {k:<12} {v.get('label',''):<20}  →  {files}")
        except Exception:
            print("  (template data unavailable)")


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("description")
    p.add_argument("--output", "-o", default=None)
    p.add_argument("--list-types", action="store_true")
    args = p.parse_args()
    if args.list_types:
        ProjectBuilder.list_types()
    else:
        ProjectBuilder().build(args.description, output_name=args.output)
