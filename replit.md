# NeuralSpine Framework

## Overview
Autonomous Python debugging system. Drop a broken script in, get a patched, audited, version-tracked file back — no human in the loop. Also supports build mode: scaffold new projects from plain-English descriptions.

## Entry Points
- `python session.py` — interactive chat-style session (recommended)
- `python session.py --model /path/to/model.gguf --target test/test.py`
- `python run.py` — legacy direct mode (debug)
- `python run.py --build "description" --model /path/to/model.gguf` — build mode

## Module Architecture (all modules ≤ 290 lines)
```
session.py                 Lean REPL — boot, run loop, routing; inherits SessionCommands
run.py                     Orchestrator — wires subsystems + Flow.pulse at every node

core/ansi.py               Shared ANSI colours (_c, _C_*), _pulse helper (imported by session + commands)
core/commands.py           SessionCommands mixin — all _cmd_* handlers extracted from session.py
core/prompt_builder.py     Centralised LLM prompt construction (repair, plan_hint, build_file)

core/engine.py             AI Surgeon — compressed context, memory hint, rename guard, label threading
core/simulator.py          NeuralSimulator — sys.settrace + cross-module crash detection (loads data/)
core/planner.py            RepairPlanner — AST diagnosis + foundation rule matching (loads data/)
core/builder.py            ProjectBuilder — scaffold new projects → ../projects/<name>/ (loads data/)
core/inspector.py          Value introspection extracted from simulator (safe_repr, inspect_value)
core/exporter.py           Training data export extracted from mutations.py (Alpaca/LLaMA format)
core/reward.py             RewardEngine — 8 reward signals including RLHF memory_usage
core/mutations.py          MutationLogger — heal recorder; export delegated to core/exporter.py
core/memory.py             MemoryIndex — long-term pattern recall from mutations.jsonl
core/context_compressor.py Hierarchical context compression (2000 char budget)
core/llm_loader.py         GPU auto-detect: CUDA → Metal → Vulkan → CPU; spine_config.json

monitor/tracker.py         Sentinel — logs, snapshot (with label), rollback, backups/index.json
monitor/auditor.py         SpineAuditor — reward adapter (memory_used passthrough)

data/error_patterns.json   Error pattern templates (severity, hypothesis, guard) — loaded by simulator
data/repair_strategies.json  Strategy + rule_tag maps per error type — loaded by planner
data/project_templates.json  Project type templates + keyword maps — loaded by builder
```

## Rollback Labels
Every snapshot written to `backups/` is indexed in `backups/index.json`:
- Auto-label: `"pre-heal: ZeroDivisionError @ line 11"` (set by Orchestrator in run.py)
- Manual label: type `rollback` → use `l N` to label any checkpoint with a free-text label + note
- Relabeling: `sentinel.label_backup(filename, label, note)` — can set `"stable"` etc. at any time
- Labels survive session restarts (persisted in JSON, not in-memory)

## Rollback UI (`rollback` command)
```
  ROLLBACK CHECKPOINTS  (3 snapshots)
  ──────────────────────────────────────────────────────────────
  1  test_20260505_165338.py  2026-05-05 16:53:38  [pre-heal: ZeroDivisionError @ line 11]
  2  test_20260504_143200.py  2026-05-04 14:32:00  [stable]  "confirmed working baseline"
  3  test_20260503_091500.py  2026-05-03 09:15:00  [snapshot]
  ──────────────────────────────────────────────────────────────
  [N] restore  [l N] label  [Enter] cancel :
```

## Key Design Decisions
- **Module size budget**: all modules ≤ 290 lines; data dicts extracted to `data/*.json`
- **Mixin pattern**: `Session(SessionCommands)` — commands in their own file, session stays thin
- **Shared ANSI helpers**: `core/ansi.py` — one definition of `_c`, `_C_*`, `_pulse` for both files
- **Prompt unification**: `core/prompt_builder.py` — all LLM prompt construction in one testable place
- **Data separation**: `data/` folder holds JSON with patterns, strategies, templates (main bloat source)
- **Value inspection**: `core/inspector.py` — extracted from simulator; handles tensors, dicts, lists
- **Export delegation**: `mutations.py` delegates to `core/exporter.py` (Alpaca/LLaMA-Factory format)
- **Token budget**: MAX_CONTEXT_CHARS=2000, _MAX_HINT_CHARS=600, n_ctx=4096, max_tokens=1500
- **debugflow**: headless connection at startup; Flow.pulse at every orchestration node
- **ContextStream**: scans the TARGET PROJECT directory (not the framework)
- **Ctrl+C**: SIGINT handler — prints a message and continues the session loop safely
- **Prompt indicator**: `NeuralSpine [filename.py] [backend] >` — active target + LLM backend
- **Memory**: MemoryIndex indexes mutations.jsonl by `error_type::crash_function`
- **RLHF**: 8th reward signal `memory_usage` (+1.5 when hint worked, -0.5 when it didn't)
- **Rename guard**: Engine detects when LLM removes public function names
- **Plans**: Large plan objects written to `plans/<name>_<ts>_plan.json`
- **Permission gate**: `.spine_gate` file required for apply_fix to write to disk
- **Build output**: `../projects/<name>/` — one level above framework root, safely isolated
- **Cross-module detection**: simulator walks full traceback; `cross_module: true` flagged in DNA

## Installed Packages (pythonlibs)
- `context-stream` v1.0.3 (pip --no-deps + deps)
- `debugflow` v1.0.5 (pip --no-deps + deps)

## Folder Structure
```
Framework/
├── session.py              Entry point (interactive, lean — inherits SessionCommands)
├── run.py                  Orchestrator (legacy + Orchestrator class)
├── core/                   All subsystems (≤ 290 lines each)
│   ├── ansi.py             ANSI helpers (shared)
│   ├── commands.py         SessionCommands mixin (all _cmd_*)
│   ├── prompt_builder.py   LLM prompt assembly (all prompts)
│   ├── inspector.py        Value introspection (extracted from simulator)
│   ├── exporter.py         Training data export (extracted from mutations)
│   ├── engine.py           AI Surgeon (label-threaded apply_fix)
│   ├── simulator.py        Crash tracer (loads data/error_patterns.json)
│   ├── planner.py          Repair planner (loads data/repair_strategies.json)
│   ├── builder.py          Project scaffolder (loads data/project_templates.json)
│   ├── reward.py           RewardEngine (8 signals)
│   ├── mutations.py        Heal recorder (export → exporter.py)
│   ├── memory.py           MemoryIndex
│   ├── context_compressor.py
│   └── llm_loader.py
├── data/                   JSON data files (extracted from heavy modules)
│   ├── error_patterns.json
│   ├── repair_strategies.json
│   └── project_templates.json
├── monitor/tracker.py      Sentinel — logs, snapshots, backups/index.json labels
├── monitor/auditor.py      SpineAuditor
├── cloud/cloud.py          S3 sync (optional)
├── docs/foundation.md      12 rule-sets for LLM prompts
├── context/                Project summary + ContextStream cache
├── logs/                   Runtime logs (framework.log, Project.log, error_dna.json, …)
├── plans/                  Large plan JSON files
├── backups/                File snapshots before each patch + index.json (labels)
└── spine_config.json       GPU backend config

../projects/                Built projects (outside framework — safe isolation)
    └── <project_name>/
```

## Reward Signals (core/reward.py)
1. syntax         (+2.0 / -10.0)
2. execution      (+1.0 /  -5.0)
3. ghost_pass     (+1.0 /  -1.0)
4. structure      ( 0.0 /  -2.0)
5. import_safety  ( 0.0 / -3.0 each)
6. semantic       (+1.0 /   0.0)
7. crash_fix      (+2.0 /   0.0)
8. memory_usage   (+1.5 /  -0.5) — RLHF signal

Grades: PASS ≥ 3.0 | WARN 0–2.9 | FAIL < 0 → retry

## Log Files
- `logs/framework.log`       — NeuralSpine internals
- `logs/Project.log`         — surgery events (snapshots, rollbacks, fixes)
- `logs/mutations.jsonl`     — one record per heal cycle (includes memory_used flag)
- `logs/error_dna.json`      — crash analysis (written by NeuralSimulator)
- `logs/repair_plan.json`    — planner output
- `logs/pending_prompt.txt`  — full LLM prompt (stub mode)
- `logs/training_data.jsonl` — exported fine-tuning dataset
- `backups/index.json`       — checkpoint labels + notes (stable / pre-heal / custom)
- `spine_config.json`        — GPU backend config (project root)
- `plans/`                   — large plan JSON files
