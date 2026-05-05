"""
SessionCommands — mixin class holding all interactive _cmd_* handlers.

Extracted from session.py so each file stays under 200 lines.
Inherited by Session (session.py) which provides self.root, self.target,
self.llm_callable, self.backend, self._get_orchestrator(),
self._reset_orchestrator().

Rollback labels are read from / written to backups/index.json via
sentinel.label_backup() and sentinel.get_index().
"""

import json
import shutil
import time
from pathlib import Path

from core.ansi import _c, _C_BOLD, _C_DIM, _C_GREEN, _C_YELLOW, _C_RED, _C_CYAN, _pulse
from monitor.tracker import sentinel


# ── Shared helper (used by _cmd_plan) ─────────────────────────────────────────

def _write_plan_file(plan: dict, target_name: str, root: Path) -> Path:
    plans_dir = root / "plans"
    plans_dir.mkdir(exist_ok=True)
    ts  = time.strftime("%Y%m%d_%H%M%S")
    out = plans_dir / f"{target_name}_{ts}_plan.json"
    out.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    print(f"  Plan written → {out.relative_to(root)}")
    return out


# ─────────────────────────────────────────────────────────────────────────────

class SessionCommands:
    """Mixin — provides all _cmd_* methods. Requires a Session parent."""

    # ── plan ──────────────────────────────────────────────────────────────────

    def _cmd_plan(self):
        dna_path = self.root / "logs" / "error_dna.json"
        if not dna_path.exists():
            print(f"  {_c('No error_dna.json found.', _C_YELLOW)} "
                  f"Run {_c('sim', _C_CYAN)} first to capture a crash.")
            return
        _pulse("RepairPlanner", params={"target": self.target}, node_type="processing",
               file=str(self.root / "core" / "planner.py"), module="planner")
        t0 = time.time()
        from core.planner import RepairPlanner
        plan = RepairPlanner(project_root=self.root).plan_from_file(str(dna_path))
        if plan:
            _write_plan_file(plan, Path(self.target).stem, self.root)
            _pulse("RepairPlanner", returns={"grade": "plan_ready"},
                   node_type="success", duration_ms=round((time.time() - t0) * 1000))
        else:
            _pulse("RepairPlanner", returns="failed", node_type="nuke")

    # ── sim ───────────────────────────────────────────────────────────────────

    def _cmd_simulate(self):
        _pulse("NeuralSimulator", params={"target": self.target}, node_type="processing",
               file=str(self.root / "core" / "simulator.py"), module="simulator")
        t0 = time.time()
        print(f"\n  {_c('SIMULATOR', _C_CYAN, _C_BOLD)}  scanning → {_c(self.target, _C_CYAN)}")
        from core.simulator import NeuralSimulator
        dna     = NeuralSimulator(project_root=self.root).run_file(self.root / self.target)
        elapsed = round((time.time() - t0) * 1000)
        if dna is None:
            print(f"  {_c('✓ Clean run', _C_GREEN)} — no crash detected.  ({elapsed}ms)")
            _pulse("NeuralSimulator", returns="clean", node_type="success", duration_ms=elapsed)
        else:
            _pulse("NeuralSimulator",
                   returns={"error": dna.get("error_type"), "line": dna.get("crash_line")},
                   node_type="nuke", duration_ms=elapsed)
            print(f"\n  {_c('→ Run', _C_DIM)} {_c('plan', _C_CYAN)} {_c('to generate a repair plan', _C_DIM)}")
            print(f"  {_c('→ Run', _C_DIM)} {_c('heal', _C_CYAN)} {_c('for fully autonomous repair', _C_DIM)}")

    # ── heal ──────────────────────────────────────────────────────────────────

    def _cmd_heal(self):
        _pulse("Orchestrator.heal", params={"target": self.target}, node_type="processing",
               file=str(self.root / "run.py"), module="run")
        t0   = time.time()
        orch = self._get_orchestrator()
        orch.llm_callable = self.llm_callable
        from core.engine import surgeon
        if self.llm_callable and surgeon.llm_callable is None:
            surgeon.llm_callable = self.llm_callable
        orch.run_terrain()
        _pulse("Orchestrator.heal", returns="done", node_type="success",
               duration_ms=round((time.time() - t0) * 1000))

    # ── build ─────────────────────────────────────────────────────────────────

    def _cmd_build(self, description: str):
        _pulse("ProjectBuilder", params={"desc": description[:40]}, node_type="processing",
               file=str(self.root / "core" / "builder.py"), module="builder")
        t0     = time.time()
        result = self._get_orchestrator().build_project(description)
        out_dir = result.get("output_dir", "")
        if out_dir:
            print(f"  {_c('Output', _C_DIM)} → {_c(out_dir, _C_CYAN)}")
        _pulse("ProjectBuilder",
               returns={"files": len(result.get("files_written", []))},
               node_type="success", duration_ms=round((time.time() - t0) * 1000))

    # ── memory ────────────────────────────────────────────────────────────────

    def _cmd_memory(self):
        from core.memory import memory_index
        memory_index.load()
        stats = memory_index.stats()
        print(f"\n  {_c('MEMORY INDEX', _C_CYAN, _C_BOLD)}")
        print(f"  Signatures indexed : {stats['indexed_signatures']}")
        print(f"  Total records      : {stats['total_records']}")
        if stats.get("top_signatures"):
            print("  Top patterns:")
            for sig, recs in stats["top_signatures"]:
                print(f"    {_c(f'[{len(recs)}x]', _C_YELLOW)}  {sig}")
        print()

    # ── stats ─────────────────────────────────────────────────────────────────

    def _cmd_stats(self):
        from core.mutations import MutationLogger
        MutationLogger(project_root=self.root).print_stats()

    # ── projects ──────────────────────────────────────────────────────────────

    def _cmd_projects(self):
        projects_dir = self.root.parent / "projects"
        print(f"\n  {_c('BUILT PROJECTS', _C_CYAN, _C_BOLD)}  →  {projects_dir}")
        if not projects_dir.exists():
            print(f"  {_c('No projects built yet.', _C_DIM)}  Use {_c('build', _C_CYAN)} to scaffold one.")
            print()
            return
        found = sorted(
            [d for d in projects_dir.iterdir() if d.is_dir()],
            key=lambda d: d.stat().st_mtime, reverse=True,
        )
        if not found:
            print(f"  {_c('No projects found.', _C_DIM)}")
        else:
            for d in found:
                ptype = ""
                bp_path = d / "build_plan.json"
                if bp_path.exists():
                    try:
                        ptype = f"  {_c(json.loads(bp_path.read_text()).get('type_label', ''), _C_DIM)}"
                    except Exception:
                        pass
                files = list(d.rglob("*.py"))
                print(f"  {_c('►', _C_GREEN)} {_c(d.name, _C_BOLD)}{ptype}  "
                      f"{_c(f'({len(files)} .py files)', _C_DIM)}")
                print(f"    {_c(str(d), _C_DIM)}")
        print()

    # ── rollback (with labels) ─────────────────────────────────────────────────

    def _cmd_rollback(self):
        backups_dir = self.root / "backups"
        if not backups_dir.exists() or not any(backups_dir.glob("*.bak")):
            print(f"  {_c('No snapshots found.', _C_YELLOW)} "
                  "Snapshots are created automatically before each heal.")
            return

        baks  = sorted(backups_dir.glob("*.bak"), key=lambda f: f.stat().st_mtime, reverse=True)
        index = sentinel.get_index()        # {filename: {label, note, ts}}

        print(f"\n  {_c('ROLLBACK CHECKPOINTS', _C_CYAN, _C_BOLD)}  ({len(baks)} snapshots)")
        print(f"  {_c('─'*62, _C_DIM)}")
        for i, bak in enumerate(baks, 1):
            entry  = index.get(bak.name, {})
            label  = entry.get("label") or "snapshot"
            note   = entry.get("note", "")
            ts_str = self._parse_bak_ts(bak.name)
            label_tag = _c(f"[{label}]", _C_GREEN if label == "stable" else _C_YELLOW)
            note_tag  = f"  {_c(note, _C_DIM)}" if note else ""
            print(f"  {_c(str(i), _C_YELLOW)}  {_c(bak.stem, _C_BOLD)}"
                  f"  {_c(ts_str, _C_DIM)}  {label_tag}{note_tag}")
        print(f"  {_c('─'*62, _C_DIM)}")

        raw = input(
            f"  {_c('[N]', _C_YELLOW)} restore  "
            f"{_c('[l N]', _C_CYAN)} label  "
            f"{_c('[Enter]', _C_DIM)} cancel : "
        ).strip()

        if not raw:
            print(f"  {_c('Cancelled.', _C_DIM)}")
            return

        # ── label a checkpoint ────────────────────────────────────────────────
        if raw.lower().startswith("l") and len(raw) > 1:
            try:
                idx = int(raw[1:].strip()) - 1
                if not (0 <= idx < len(baks)):
                    raise ValueError
            except ValueError:
                print(f"  {_c('Invalid checkpoint number.', _C_RED)}")
                return
            chosen = baks[idx]
            label  = input(f"  Label for checkpoint {idx+1}: ").strip()
            if not label:
                print(f"  {_c('No label entered — unchanged.', _C_DIM)}")
                return
            note = input(f"  Note {_c('(optional)', _C_DIM)}: ").strip()
            sentinel.label_backup(chosen.name, label, note)
            print(f"  {_c('✓ Labeled', _C_GREEN)}  checkpoint {idx+1}: "
                  f"{_c(repr(label), _C_BOLD)}")
            if note:
                print(f"    Note: {_c(note, _C_DIM)}")
            return

        # ── restore a checkpoint ──────────────────────────────────────────────
        try:
            idx = int(raw) - 1
            if not (0 <= idx < len(baks)):
                raise ValueError
        except ValueError:
            print(f"  {_c('Invalid selection.', _C_RED)}")
            return

        chosen    = baks[idx]
        dest      = self._resolve_restore_dest(chosen)
        confirm   = input(
            f"  Restore {_c(chosen.name, _C_CYAN)} → "
            f"{_c(str(dest.relative_to(self.root)), _C_BOLD)}? "
            f"{_c('[y/N]', _C_DIM)}: "
        ).strip().lower()

        if confirm != "y":
            print(f"  {_c('Cancelled.', _C_DIM)}")
            return

        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(chosen, dest)
            sentinel.project_log.info(f"ROLLBACK (manual): {dest.name} ← {chosen.name}")
            print(f"  {_c('✓ Restored', _C_GREEN)}  {dest.relative_to(self.root)}")
            entry = sentinel.get_index().get(chosen.name, {})
            if entry.get("label") not in (None, "snapshot", "pre-heal"):
                print(f"  Label: {_c(entry['label'], _C_YELLOW)}  "
                      + (_c(entry.get("note", ""), _C_DIM) if entry.get("note") else ""))
            self._reset_orchestrator()
        except Exception as e:
            print(f"  {_c(f'Restore failed: {e}', _C_RED)}")

    # ── Rollback helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _parse_bak_ts(name: str) -> str:
        parts = name.rsplit("_", 2)          # ['test', 'YYYYMMDD', 'HHMMSS.py.bak']
        if len(parts) == 3:
            try:
                d, t = parts[1], parts[2].split(".")[0]
                return f"{d[:4]}-{d[4:6]}-{d[6:]}  {t[:2]}:{t[2:4]}:{t[4:]}"
            except Exception:
                pass
        return ""

    def _resolve_restore_dest(self, bak: Path) -> Path:
        stem_full = bak.stem                 # 'test_20260505_163000.py'
        parts     = stem_full.rsplit("_", 2)
        orig_name = (parts[0] + Path(stem_full).suffix) if len(parts) == 3 else stem_full

        candidates = [c for c in self.root.rglob(orig_name)
                      if "backups" not in c.parts]
        if not candidates:
            return self.root / self.target
        if len(candidates) == 1:
            return candidates[0]
        target_name = Path(self.target).name
        return next((c for c in candidates if c.name == target_name), candidates[0])
