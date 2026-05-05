"""
Engine — AI Surgeon.

Repair modes
------------
  SURGICAL (default when planner extracts a crash function):
    Send only the crashing function → LLM fixes just that → stitch back.
    Token cost: O(function size), not O(file size).

  FULL-FILE (fallback for module-level code, lambdas, or very small files):
    Send the whole file → LLM returns the whole corrected file.

Uses core/prompt_builder for all prompt construction.
Threads a snapshot label through apply_fix → sentinel.create_snapshot.
"""

import ast
import hashlib
import json
import time
from pathlib import Path

from monitor.tracker import sentinel
from core import prompt_builder as _pb

_FRAMEWORK_ROOT = Path(__file__).resolve().parent.parent


class Engine:

    def __init__(self, llm_callable=None):
        self.llm_callable = llm_callable
        self.project_root = _FRAMEWORK_ROOT
        self.log_dir      = self.project_root / "logs"
        self.log_dir.mkdir(exist_ok=True)
        self.context_path = self.project_root / "context" / "project_summary.json"

        try:
            from debugflow.spinelink import SpineLink
            self.linker = SpineLink()
        except ImportError:
            self.linker = None

        try:
            from core.context_compressor import ContextCompressor
            self.compressor = ContextCompressor(project_root=self.project_root)
        except Exception:
            self.compressor = None

        try:
            from core.memory import MemoryIndex
            self.memory = MemoryIndex(project_root=self.project_root)
            self.memory.load()
        except Exception:
            self.memory = None

        mode = "LLM CONNECTED" if llm_callable else "STUB MODE — prompts → logs/pending_prompt.txt"
        print(f"ENGINE: {mode}")

    def set_llm(self, llm_callable):
        self.llm_callable = llm_callable

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _pulse(self, node, params=None, returns=None, node_type="pulse", duration_ms=None):
        try:
            from debugflow.flow_bridge import Flow
            if Flow._connected:
                Flow.pulse(node=node, params=params, returns=returns,
                           node_type=node_type, file=str(Path(__file__)),
                           line=1, module="engine", duration_ms=duration_ms)
        except Exception:
            pass

    def _compressed_ctx(self, file_path: Path, crash_line: int, project_map: dict) -> str:
        if self.compressor:
            try:
                return self.compressor.compress(file_path, crash_line, project_map)
            except Exception:
                pass
        try:
            data = json.loads(self.context_path.read_text(encoding="utf-8"))
            for item in data.get("map", []):
                if Path(item["file"]).name == file_path.name:
                    return (f"Intent: {item.get('intent', '')}\n"
                            f"Index: {json.dumps(item.get('index', {}))}")
        except Exception:
            pass
        return "No context available."

    def _memory_block(self, error_dna) -> tuple:
        if not self.memory:
            return "", False
        error_type = error_dna.get("error_type", "") if isinstance(error_dna, dict) else ""
        crash_fn   = error_dna.get("crash_function", "") if isinstance(error_dna, dict) else ""
        if not error_type:
            return "", False
        hint, used = self.memory.build_hint(error_type, crash_fn)
        if hint:
            sentinel.framework_log.info(f"ENGINE: Memory hint injected for {error_type}::{crash_fn}")
            return f"\n{hint}\n", True
        return "", False

    def call_llm(self, prompt: str):
        if self.llm_callable:
            try:
                return self.llm_callable(prompt)
            except Exception as e:
                sentinel.framework_log.error(f"ENGINE: LLM call failed: {e}")
                return None
        prompt_file = self.log_dir / "pending_prompt.txt"
        prompt_file.write_text(prompt, encoding="utf-8")
        sentinel.framework_log.info(f"ENGINE: Stub — prompt ({len(prompt)} chars) → pending_prompt.txt")
        print(f"\nENGINE: No LLM connected. Prompt → {prompt_file}\n")
        return None

    def clean_output(self, raw: str) -> str:
        import re
        m = re.search(r"```(?:python)?\s*(.*?)\s*```", raw, re.DOTALL)
        return m.group(1).strip() if m else raw.strip()

    def validate_syntax(self, code: str):
        try:
            ast.parse(code)
            return True, None
        except SyntaxError as e:
            return False, f"Line {e.lineno}: {e.msg}"

    def _rename_guard(self, original: str, healed: str) -> list:
        def pub_fns(src):
            try:
                return {n.name for n in ast.walk(ast.parse(src))
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and not n.name.startswith("_")}
            except Exception:
                return set()
        return list(pub_fns(original) - pub_fns(healed))

    # ── Surgical stitch ───────────────────────────────────────────────────────

    def _stitch_function(self, original_code: str, fn_name: str, fixed_fn: str) -> str:
        """Replace fn_name in original_code with fixed_fn. Returns None on failure."""
        try:
            tree  = ast.parse(original_code)
            lines = original_code.splitlines(keepends=True)
            for node in ast.walk(tree):
                if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and node.name == fn_name):
                    start  = node.lineno - 1        # 0-indexed start line
                    end    = node.end_lineno         # exclusive end line (1-indexed = OK)
                    result = (
                        "".join(lines[:start])
                        + fixed_fn.rstrip() + "\n"
                        + "".join(lines[end:])
                    )
                    sentinel.framework_log.info(
                        f"ENGINE: Surgical stitch — replaced {fn_name}() "
                        f"(lines {start+1}–{end})"
                    )
                    return result
        except Exception as e:
            sentinel.framework_log.warning(f"ENGINE: Stitch failed ({e}) — falling back to full rewrite.")
        return None

    # ── Core surgery ───────────────────────────────────────────────────────────

    def generate_heal(self, file_path_rel, error_dna, frame=None,
                      prompt_hint: str = None, project_map: dict = None,
                      crash_line: int = 0, fn_source: str = None, fn_name: str = None):
        """
        Returns (cleaned_code | None, memory_used_bool).

        Surgical mode (preferred): if fn_source + fn_name provided, sends only
        the crash function to the LLM, then stitches the fix back.
        Full-file mode (fallback): sends the whole file when surgical fails or
        fn_source is unavailable.
        """
        t0 = time.time()
        self._pulse("Engine.generate_heal",
                    params={"file": str(file_path_rel)[-30:], "crash_line": crash_line,
                            "mode": "surgical" if fn_source else "full"},
                    node_type="processing")

        file_path = (Path(file_path_rel) if Path(str(file_path_rel)).is_absolute()
                     else self.project_root / file_path_rel)
        try:
            current_code = file_path.read_text(encoding="utf-8")
        except Exception as e:
            sentinel.framework_log.error(f"ENGINE: Cannot read target: {e}")
            return None, False

        mem_text, mem_used = self._memory_block(error_dna)
        dna_str            = error_dna if isinstance(error_dna, str) else json.dumps(error_dna, indent=2)
        planner_block      = f"\n{prompt_hint}\n" if prompt_hint else ""

        # ── Surgical mode ─────────────────────────────────────────────────────
        if fn_source and fn_name:
            mode   = "SURGICAL"
            prompt = _pb.surgical_repair_prompt(fn_source, fn_name, dna_str,
                                                planner_block, mem_text)
            sentinel.framework_log.info(
                f"ENGINE: {mode} prompt {len(prompt)} chars — fixing only {fn_name}(). "
                f"Calling LLM..."
            )
            raw = self.call_llm(prompt)
            if raw:
                fixed_fn = self.clean_output(raw)
                stitched = self._stitch_function(current_code, fn_name, fixed_fn)
                if stitched:
                    ok, err = self.validate_syntax(stitched)
                    if ok:
                        renames = self._rename_guard(current_code, stitched)
                        if renames:
                            sentinel.framework_log.warning(
                                f"ENGINE: Rename guard triggered: {renames}")
                        self._pulse("Engine.generate_heal",
                                    returns={"mode": mode, "chars": len(stitched),
                                             "memory_used": mem_used},
                                    node_type="success",
                                    duration_ms=round((time.time()-t0)*1000))
                        return stitched, mem_used
                    else:
                        sentinel.framework_log.warning(
                            f"ENGINE: Surgical result has syntax error ({err}). "
                            "Falling back to full-file mode.")
                # Stitch failed or syntax error — fall through to full mode

        # ── Full-file mode (fallback) ─────────────────────────────────────────
        mode   = "FULL-FILE"
        ctx    = self._compressed_ctx(file_path, crash_line, project_map or {})
        telemetry = "No live telemetry."
        if self.linker and frame:
            try:
                payload   = self.linker.get_llm_payload(type(error_dna), error_dna, frame)
                telemetry = f"Shapes: {json.dumps({k: v for k, v in payload.get('local_shapes', {}).items() if v})}"
            except Exception:
                pass
        prompt = _pb.repair_prompt(current_code, ctx, telemetry, dna_str,
                                   planner_block, mem_text)
        sentinel.framework_log.info(
            f"ENGINE: {mode} prompt {len(prompt)} chars. Calling LLM...")
        raw = self.call_llm(prompt)
        if raw is None:
            self._pulse("Engine.generate_heal", returns="stub", node_type="nuke",
                        duration_ms=round((time.time()-t0)*1000))
            return None, mem_used

        cleaned = self.clean_output(raw)
        renames = self._rename_guard(current_code, cleaned)
        if renames:
            sentinel.framework_log.warning(f"ENGINE: Renamed public fns: {renames}")
            print(f"\n⚠️  FLOW GUARD: LLM renamed public function(s): {renames}")

        self._pulse("Engine.generate_heal",
                    returns={"mode": mode, "chars": len(cleaned), "memory_used": mem_used},
                    node_type="success", duration_ms=round((time.time()-t0)*1000))
        return cleaned, mem_used

    def apply_fix(self, file_path_rel, new_code: str, reward: float,
                  rationale: str, label: str = None) -> bool:
        self._pulse("Engine.apply_fix", params={"reward": round(reward, 2)}, node_type="processing")

        if reward < 0:
            sentinel.framework_log.warning(f"ENGINE: Rejected. Reward: {reward:.2f}")
            self._pulse("Engine.apply_fix", returns="rejected", node_type="nuke")
            return False

        if not sentinel.has_permission():
            self._pulse("Engine.apply_fix", returns="no_permission", node_type="nuke")
            return False

        full_path = (Path(file_path_rel) if Path(str(file_path_rel)).is_absolute()
                     else self.project_root / file_path_rel)
        try:
            rel = full_path.relative_to(self.project_root)
        except ValueError:
            rel = Path(file_path_rel)

        if sentinel.create_snapshot(str(rel), label=label):
            try:
                full_path.write_text(new_code, encoding="utf-8")
                sentinel.log_mutation(str(rel), rationale, success=True)
                sentinel.framework_log.info(f"ENGINE: Fix applied → {full_path.name}")
                self._pulse("Engine.apply_fix",
                            returns={"file": full_path.name, "reward": round(reward, 2)},
                            node_type="success")
                return True
            except Exception as e:
                sentinel.framework_log.error(f"ENGINE: Write error: {e}. Rolling back.")
                sentinel.rollback(str(rel))
                self._pulse("Engine.apply_fix", returns=f"write_error:{e}", node_type="nuke")
        return False


surgeon = Engine()
