"""
Orchestrator — NeuralSpine entry point.

Interactive session (recommended):
    python session.py
    python session.py --model /path/to/model.gguf

Legacy direct mode (still supported):
    python run.py
    python run.py test/test.py
    python run.py --build "a flask REST API with user auth and SQLite"
    python run.py --build "..." --output my_tool --model /path/to/model.gguf

Repair modes
------------
  Surgical  (default): planner extracts the crash function → LLM fixes just
            that function → engine stitches it back. Minimal tokens.
  Full-file (fallback): used when the crash is at module level, in a lambda,
            or when surgical stitching fails.

Deduplication
-------------
  _seen_fix_hashes tracks MD5(fix_code) within a terrain run. If the LLM
  returns the same patch twice the circuit breaks immediately — avoids
  infinite heal loops when the model is stuck.
"""

import hashlib
import sys
import time
import traceback as tb_module
import json
from pathlib import Path

_FRAMEWORK_DIR = Path(__file__).resolve().parent
if str(_FRAMEWORK_DIR) not in sys.path:
    sys.path.insert(0, str(_FRAMEWORK_DIR))

from monitor.tracker import sentinel
from core.engine     import surgeon
from monitor.auditor import SpineAuditor
from core.simulator  import NeuralSimulator
from core.planner    import RepairPlanner
from core.mutations  import MutationLogger
from core.builder    import ProjectBuilder


# ── Optional: SpineLink ──────────────────────────────────────────────────────
try:
    from debugflow.spinelink import SpineLink as _SpineLink
    _SPINELINK_AVAILABLE = True
except ImportError:
    _SPINELINK_AVAILABLE = False


class _SpineLinkStub:
    def get_llm_payload(self, exc_type, exc_value, frame):
        return {
            "error_type":    exc_type.__name__ if exc_type else "Unknown",
            "error_message": str(exc_value),
            "local_shapes":  {},
            "locals":        {k: repr(v) for k, v in frame.f_locals.items()} if frame else {},
        }
    def ignite_ghost_pipeline(self):
        pass


# ── Optional: ContextStream ──────────────────────────────────────────────────
try:
    from context_stream import ContextStream as _ContextStream
    _CONTEXT_STREAM_AVAILABLE = True
except ImportError:
    _CONTEXT_STREAM_AVAILABLE = False


def _pulse(node_name, params=None, returns=None, node_type="pulse",
           file=None, line=None, module=None, duration_ms=None):
    try:
        from debugflow.flow_bridge import Flow
        if Flow._connected:
            Flow.pulse(node=node_name, params=params, returns=returns,
                       node_type=node_type, file=file, line=line,
                       module=module, duration_ms=duration_ms)
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────────────────────

class Orchestrator:
    def __init__(self, target="test/test.py", llm_callable=None):
        self.root_dir         = _FRAMEWORK_DIR
        self.target           = (self.root_dir / target).resolve()
        self.rules_path       = self.root_dir / "docs" / "foundation.md"
        self.max_heals        = 6
        self.current_heals    = 0
        self.total_start_time = time.time()
        self._seen_fix_hashes: set = set()

        sentinel.framework_log.info(f"ORCHESTRATOR: Entry point → {self.target}")

        # SpineLink (INFO — not a warning if missing, it's optional)
        if _SPINELINK_AVAILABLE:
            self.linker = _SpineLink()
        else:
            self.linker = _SpineLinkStub()
            sentinel.framework_log.info("ORCHESTRATOR: SpineLink not available — using stub.")

        # ContextStream (INFO — expected when not installed)
        target_project_root     = self.target.parent
        self._context_scan_root = target_project_root
        if _CONTEXT_STREAM_AVAILABLE:
            self.context_brain  = _ContextStream(str(target_project_root))
            self._use_live_scan = True
            sentinel.framework_log.info(
                f"CONTEXT-STREAM: Scanning target project → {target_project_root}")
        else:
            self.context_brain  = None
            self._use_live_scan = False
            sentinel.framework_log.info(
                "ORCHESTRATOR: ContextStream not available — using context/project_summary.json.")

        self.simulator       = NeuralSimulator(project_root=self.root_dir)
        self.planner         = RepairPlanner(project_root=self.root_dir)
        self.mutation_logger = MutationLogger(project_root=self.root_dir)
        self.project_builder = ProjectBuilder(project_root=self.root_dir,
                                              llm_callable=llm_callable)
        try:
            from core.memory import MemoryIndex
            self.memory = MemoryIndex(project_root=self.root_dir)
            self.memory.load()
        except Exception:
            self.memory = None

        if llm_callable and surgeon.llm_callable is None:
            surgeon.llm_callable = llm_callable

        _pulse("Orchestrator.init", params={"target": Path(target).name},
               node_type="processing", file=str(Path(__file__)), line=1, module="run")

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _get_foundation_rules(self) -> str:
        if self.rules_path.exists():
            return self.rules_path.read_text(encoding="utf-8")
        sentinel.framework_log.info(f"ORCHESTRATOR: foundation.md not found at {self.rules_path}")
        return "No specific foundation rules provided."

    def _get_context_summary(self):
        if self._use_live_scan and self.context_brain:
            try:
                print(f"\n  CONTEXT-STREAM: Scanning → {self._context_scan_root}")
                project_map, stats = self.context_brain.run(auto_inject=False)
                return project_map or {}, stats or {}
            except Exception as e:
                sentinel.framework_log.info(f"ORCHESTRATOR: Live scan failed ({e}). Using cache.")
        context_json = self.root_dir / "context" / "project_summary.json"
        if context_json.exists():
            with open(context_json, "r", encoding="utf-8") as f:
                return json.load(f), {}
        return {}, {}

    def _count_ast_nodes(self, file_path: Path) -> int:
        import ast
        try:
            return sum(1 for _ in ast.walk(ast.parse(file_path.read_text(encoding="utf-8"))))
        except Exception:
            return 10

    def _attempt_sync(self):
        try:
            from cloud.cloud import cloud_bridge
            cloud_bridge.upload_fix(self.target, f"v{self.current_heals}")
        except Exception:
            pass

    def _print_formatted_summary(self, stats: dict):
        print("\n" + "─" * 50)
        print("🏁 SCAN COMPLETE")
        if stats:
            print(f"  Duration    : {stats.get('time_taken', 0):.2f}s")
            print(f"  Total Files : {stats.get('total_files', 0)}")
            print(f"  AI Analyzed : {stats.get('new_analyses', 0)}")
        print("─" * 50 + "\n")

    # ── Core failure handler ──────────────────────────────────────────────────

    def handle_failure(self, error_dna: str, project_summary: dict,
                       error_dna_dict: dict = None):
        sentinel.framework_log.info(
            f"ORCHESTRATOR: Heal attempt {self.current_heals + 1}/{self.max_heals} "
            f"— {self.target.name}"
        )
        _pulse("Orchestrator.handle_failure",
               params={"attempt": self.current_heals + 1,
                       "error": str(error_dna).splitlines()[-1][:40]},
               node_type="processing", file=str(Path(__file__)), module="run")

        if self.current_heals >= self.max_heals:
            print("⛔ CIRCUIT BREAKER: Max heals reached. Stopping.")
            sentinel.framework_log.info("ORCHESTRATOR: Circuit breaker triggered.")
            _pulse("Orchestrator.handle_failure", returns="circuit_breaker", node_type="nuke")
            return

        self.current_heals += 1
        print(f"\n{'─'*60}")
        print(f"🧠 AI SURGEON: Heal attempt {self.current_heals}/{self.max_heals}")
        print(f"  Target : {self.target.name}")
        print(f"  Error  : {str(error_dna).splitlines()[-1]}")
        print(f"{'─'*60}\n")

        try:
            original_code     = self.target.read_text(encoding="utf-8") if self.target.exists() else ""
            original_metadata = {"node_count": self._count_ast_nodes(self.target)}

            # ── 1. Planner ────────────────────────────────────────────────────
            prompt_hint = None
            plan        = {}
            fn_source   = None
            fn_name     = None
            if error_dna_dict:
                try:
                    plan = self.planner.plan(error_dna_dict)
                    prompt_hint = plan.get("prompt_hint")
                    fn_source   = plan.get("source_window", {}).get("function_source") or None
                    fn_name     = plan.get("source_window", {}).get("function_name") or None
                    if plan.get("original_node_count", 0) > 0:
                        original_metadata["node_count"] = plan["original_node_count"]
                    mode_tag = "SURGICAL" if fn_source else "FULL-FILE"
                    sentinel.framework_log.info(
                        f"PLANNER: Plan ready [{mode_tag}] — "
                        f"{plan['diagnosis']['error_type']} @ line {plan['diagnosis']['crash_line']}"
                    )
                    print(f"  Mode   : {'🔬 Surgical (function-only)' if fn_source else '📄 Full-file'}")
                except Exception as e:
                    sentinel.framework_log.info(f"PLANNER: Failed ({e}) — continuing without plan.")

            # ── 2. Generate fix ───────────────────────────────────────────────
            crash_line = error_dna_dict.get("crash_line", 0) if error_dna_dict else 0
            fix_result = surgeon.generate_heal(
                file_path_rel = self.target,
                error_dna     = error_dna,
                frame         = None,
                prompt_hint   = prompt_hint,
                project_map   = project_summary,
                crash_line    = crash_line,
                fn_source     = fn_source,
                fn_name       = fn_name,
            )
            fix_code, memory_used = fix_result if isinstance(fix_result, tuple) else (fix_result, False)

            if not fix_code:
                print("SURGEON: No fix generated. See logs/pending_prompt.txt.")
                _pulse("Orchestrator.handle_failure", returns="no_fix", node_type="nuke")
                return

            # ── Deduplication check ───────────────────────────────────────────
            fix_hash = hashlib.md5(fix_code.encode()).hexdigest()[:12]
            if fix_hash in self._seen_fix_hashes:
                print(f"⛔ DEDUP: LLM generated identical fix twice — it's stuck. Stopping.")
                sentinel.framework_log.info(
                    f"ORCHESTRATOR: Duplicate fix (hash={fix_hash}). Breaking loop.")
                return
            self._seen_fix_hashes.add(fix_hash)

            # ── 3. Audit ──────────────────────────────────────────────────────
            auditor = SpineAuditor(context_map=project_summary)
            print("⚖️  AUDITOR: Performing Ghost Pass...")
            reward_result = auditor.judge_full(
                original_metadata = original_metadata,
                healed_code       = fix_code,
                expected_output   = 7.07,
                original_code     = original_code,
                original_crashed  = True,
                memory_used       = memory_used,
            )
            reward = reward_result["total"]
            print(f"⚖️  AUDITOR: Reward = {reward:.2f} [{reward_result['grade']}]")
            sentinel.framework_log.info(
                f"AUDITOR: {reward:.2f} [{reward_result['grade']}] "
                f"breakdown={reward_result['breakdown']}")

            # ── 4. Apply or retry ─────────────────────────────────────────────
            if reward > -2.0:
                error_type = error_dna_dict.get("error_type", "error") if error_dna_dict else "error"
                snap_label = f"pre-heal: {error_type} @ line {crash_line}"
                success = surgeon.apply_fix(
                    file_path_rel = self.target,
                    new_code      = fix_code,
                    reward        = reward,
                    rationale     = f"[REPAIR] Score {reward:.2f} | Attempt {self.current_heals}",
                    label         = snap_label,
                )
                if success:
                    try:
                        self.mutation_logger.record_cycle(
                            original_code  = original_code,
                            error_dna_dict = error_dna_dict or {},
                            repair_plan    = plan,
                            fix_code       = fix_code,
                            reward_result  = reward_result,
                            attempt        = self.current_heals,
                            memory_used    = memory_used,
                        )
                    except Exception as e:
                        sentinel.framework_log.info(f"MUTATIONS: Record failed ({e}).")
                    self._attempt_sync()
                    print(f"✅ Heal {self.current_heals} applied (Reward: {reward:.2f}). Re-running...")
                    _pulse("Orchestrator.handle_failure",
                           returns={"heal": self.current_heals, "reward": round(reward, 2)},
                           node_type="success")
                    self.run_terrain()
            else:
                print(f"⛔ AUDITOR REJECTED: Reward {reward:.2f} too low. Retrying...")
                _pulse("Orchestrator.handle_failure", returns="rejected_retry", node_type="nuke")
                self.handle_failure(error_dna, project_summary, error_dna_dict)

        except Exception as e:
            sentinel.framework_log.error(f"ORCHESTRATOR: Internal crash in handle_failure: {e}")
            tb_module.print_exc()
            _pulse("Orchestrator.handle_failure", returns=f"crash:{e}", node_type="nuke")

    # ── Build mode ────────────────────────────────────────────────────────────

    def build_project(self, description: str, output_name: str = None) -> dict:
        sentinel.framework_log.info(f"BUILDER: Starting build — '{description}'")
        result = self.project_builder.build(description, output_name=output_name)
        sentinel.framework_log.info(
            f"BUILDER: Done — {len(result['files_written'])} files → {result['output_dir']}")
        return result

    # ── Debug mode ────────────────────────────────────────────────────────────

    def run_terrain(self, file_path=None):
        if file_path:
            self.target           = (self.root_dir / file_path).resolve()
            self.current_heals    = 0
            self._seen_fix_hashes.clear()

        _pulse("NeuralSimulator", params={"target": self.target.name},
               node_type="processing",
               file=str(self.root_dir / "core" / "simulator.py"), module="simulator")

        summary, stats = self._get_context_summary()
        if stats:
            self._print_formatted_summary(stats)

        sentinel.framework_log.info(f"ORCHESTRATOR: Launching → {self.target}")

        if not self.target.exists():
            print(f"  ERROR: Target file not found: {self.target}")
            _pulse("NeuralSimulator", returns="file_not_found", node_type="nuke")
            return

        t0       = time.time()
        dna_dict = self.simulator.run_file(self.target)
        elapsed  = round((time.time() - t0) * 1000)

        if dna_dict is None:
            print("✅ Process completed successfully.")
            sentinel.framework_log.info(f"ORCHESTRATOR: Clean run — {self.target.name}")
            _pulse("NeuralSimulator", returns="clean_run", node_type="success", duration_ms=elapsed)
            self.linker.ignite_ghost_pipeline()
        else:
            sentinel.framework_log.info(
                f"ERROR DNA captured — {dna_dict.get('error_type')} "
                f"@ {dna_dict.get('crash_function')}() line {dna_dict.get('crash_line')}")
            _pulse("NeuralSimulator",
                   returns={"error": dna_dict.get("error_type"),
                            "line":  dna_dict.get("crash_line")},
                   node_type="nuke", duration_ms=elapsed)
            self.handle_failure(
                dna_dict.get("traceback", str(dna_dict)),
                summary,
                error_dna_dict=dna_dict,
            )


# ── CLI entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="NeuralSpine Orchestrator (legacy direct mode)")
    parser.add_argument("target", nargs="?", default="test/test.py")
    parser.add_argument("--build", "-b", default=None, metavar="DESCRIPTION")
    parser.add_argument("--output", "-o", default=None)
    parser.add_argument("--model", "-m", default=None)
    args = parser.parse_args()

    llm_fn = None
    if args.model:
        try:
            from core.llm_loader import load_llm
            llm_fn, backend, _ = load_llm(_FRAMEWORK_DIR, model_path=args.model)
            print(f"LLM: {'loaded [' + backend.upper() + ']' if llm_fn else 'failed — stub mode.'}")
        except Exception as e:
            print(f"LLM: Error during load ({e}) — stub mode.")

    boss = Orchestrator(target=args.target, llm_callable=llm_fn)
    if args.build:
        boss.build_project(args.build, output_name=args.output)
    else:
        boss.run_terrain()
