# NeuralSpine Framework

Zero-click autonomous debugging system. Drop a broken Python script in; get a
patched, audited, version-tracked file back — no human in the loop.

Also supports **build mode**: describe a project in plain English, get a fully
scaffolded, working codebase written by your local llama.cpp model.

Works fully in **stub mode** with no LLM installed.

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                     Interactive Session                          │
│                        session.py                                │
│    Ctrl+C safe · target indicator · ANSI CLI · time summary      │
└────────────────────────────┬─────────────────────────────────────┘
                             │
┌────────────────────────────▼─────────────────────────────────────┐
│                        Orchestrator                              │
│                          run.py                                  │
│                                                                  │
│  DEBUG MODE                           BUILD MODE                 │
│  ┌──────────────┐  ┌─────────────┐    ┌────────────────────┐    │
│  │ NeuralSimul. │→ │ RepairPlan. │    │  ProjectBuilder     │    │
│  │core/simulat. │  │core/planner │    │  core/builder.py    │    │
│  └──────────────┘  └─────────────┘    └────────────────────┘    │
│         │                │                      │                │
│         ↓                ↓                      ↓                │
│   error_dna.json   repair_plan.json    ../projects/<name>/       │
│                          │                                       │
│              ┌───────────▼───────────┐                          │
│              │      AI Surgeon       │                           │
│              │    core/engine.py     │ ← core/llm_loader.py     │
│              │  + ContextCompressor  │   (CUDA/Metal/Vulkan/CPU) │
│              │  + MemoryIndex hint   │                           │
│              └───────────┬───────────┘                          │
│                          │                                       │
│           ┌──────────────┴──────────────┐                       │
│    ┌─────────────┐            ┌─────────────────┐               │
│    │ RewardEngine│            │  MutationLogger  │               │
│    │core/reward  │            │ core/mutations   │               │
│    │  8 signals  │            │  + RLHF memory   │               │
│    └─────────────┘            └─────────────────┘               │
└──────────────────────────────────────────────────────────────────┘
```

---

## Quick Start — Interactive Session (Recommended)

```bash
python session.py
python session.py --model /path/to/model.gguf
python session.py --target test/test.py --model /path/to/model.gguf
```

Once running, the prompt shows your active target and backend:

```
NeuralSpine [test.py] [stub] > sim
NeuralSpine [test.py] [stub] > plan
NeuralSpine [test.py] [stub] > heal
NeuralSpine [test.py] [stub] > build a flask REST API with SQLite
NeuralSpine [test.py] [stub] > projects
NeuralSpine [test.py] [stub] > memory
NeuralSpine [test.py] [stub] > config
NeuralSpine [test.py] [stub] > target path/to/other.py
NeuralSpine [test.py] [vulkan] > stats
NeuralSpine [test.py] [vulkan] > exit
```

### Keyboard Safety
- **Ctrl+C** during a command interrupts it gracefully without crashing the session.
- Type `exit` or `quit` to end the session (prints total session time).

---

## Quick Start — Legacy Direct Mode

```bash
python run.py                         # debug test/test.py
python run.py test/test.py            # explicit target
python run.py broken.py --model /path/to/model.gguf

python run.py --build "a flask REST API with user auth and SQLite"
python run.py --build "a CLI tool" --model /path/to/model.gguf --output my_tool
```

---

## sim → plan → heal Workflow

The standard debug workflow inside a session:

```
> sim       ← run target under tracer; captures Error DNA to logs/error_dna.json
> plan      ← diagnose the DNA; writes repair_plan.json + prompt hint
> heal      ← full autonomous loop (sim + plan + LLM + audit + apply + verify)
```

After `sim`, the session prints a tip: `→ Run 'plan' to generate a repair plan`.
`plan` always reads the last `logs/error_dna.json` produced by `sim`.

---

## Project Awareness

### Active target indicator
The prompt always shows which file is being debugged:
```
NeuralSpine [test.py] [vulkan] >
```

### Switching targets
```
NeuralSpine [test.py] > target other/script.py
NeuralSpine [other/script.py] >
```

### Listing built projects
```
NeuralSpine [test.py] > projects
```
Lists everything in `../projects/` (one folder above the framework root).

---

## File Structure

```
Framework/
├── session.py              Interactive CLI — entry point (recommended)
├── run.py                  Orchestrator — legacy direct mode + Orchestrator class
│
├── core/                   Core subsystems package
│   ├── engine.py           AI Surgeon — context compression, memory, rename guard
│   ├── simulator.py        NeuralSimulator — sys.settrace + cross-module detection
│   ├── planner.py          RepairPlanner — pure-logic diagnosis
│   ├── builder.py          ProjectBuilder — scaffolds projects → ../projects/
│   ├── reward.py           RewardEngine — 8-signal reward + RLHF
│   ├── mutations.py        MutationLogger — heal recorder + training export
│   ├── memory.py           MemoryIndex — long-term pattern recall
│   ├── context_compressor.py  Hierarchical LLM context builder (2000 char budget)
│   └── llm_loader.py       GPU auto-detect: CUDA → Metal → Vulkan → CPU
│
├── monitor/
│   ├── tracker.py          Sentinel — 2 log files + snapshots + rollback
│   └── auditor.py          SpineAuditor — reward adapter (memory_used passthrough)
│
├── cloud/
│   └── cloud.py            CloudBridge — S3 upload (optional)
│
├── docs/
│   └── foundation.md       12 rule-sets injected into every repair prompt
│
├── context/
│   ├── project_summary.json  Cached project context map (from ContextStream)
│   └── cache.json            Auto-created by ContextStream on first scan
│
├── plans/                  Auto-created — large plans written here
├── backups/                Auto-created — file snapshots before each patch
├── spine_config.json       GPU backend config (auto-created on first model load)
│
└── logs/                   Auto-created at runtime
    ├── framework.log       Framework internals
    ├── Project.log         Surgery events
    ├── error_dna.json      Rich crash analysis (written by NeuralSimulator)
    ├── repair_plan.json    Planner diagnosis + annotated source window
    ├── pending_prompt.txt  Full LLM prompt (stub mode)
    ├── build_prompts/      Per-file build prompts (stub mode)
    ├── mutations.jsonl     One record per successful heal cycle (+ RLHF flag)
    └── training_data.jsonl Fine-tuning dataset (exported from mutations)

../projects/                Built projects land HERE (outside framework)
    └── <project_name>/     Each project in its own folder
        ├── build_plan.json
        └── ...             Scaffolded source files
```

---

## ContextStream — What It Scans

ContextStream scans the **target project directory** (the folder containing the
file you are debugging), not the framework itself.

```
target = test/test.py
→ ContextStream scans: test/
```

This keeps scan times fast and the context relevant.
The cache file (`context/cache.json`) is created automatically on first scan.

---

## Cross-Module Crash Detection

The simulator traces execution across the **full call stack**, not just the
target file. If the crash originates in an imported module, the Error DNA
reports:

```json
{
  "target_file":  "test/test.py",
  "crash_file":   "/usr/lib/python3/fractions.py",
  "cross_module": true,
  "crash_line":   42
}
```

The planner and engine use `target_file` for code repair while the full
traceback is preserved in `traceback` for context.

---

## GPU Backend — Auto-detect

| Priority | Backend | Requirement                                |
|:--------:|---------|--------------------------------------------|
| 1        | CUDA    | `nvidia-smi` present + NVIDIA GPU          |
| 2        | Metal   | macOS + Apple Silicon (arm64)              |
| 3        | Vulkan  | `vulkaninfo` present (iGPU / AMD / Intel)  |
| 4        | CPU     | Universal fallback                         |

Override in `spine_config.json`:

```json
{
  "model_path": "/path/to/model.gguf",
  "backend": "vulkan",
  "n_gpu_layers": 20,
  "n_ctx": 4096,
  "max_tokens": 1500
}
```

---

## Logging (two files — crash data lives in error_dna.json)

| File                  | What goes there                                                     |
|-----------------------|---------------------------------------------------------------------|
| `logs/framework.log`  | NeuralSpine internals — engine, planner, auditor, memory, cloud     |
| `logs/Project.log`    | Surgery events — snapshots taken, rollbacks, fixes applied          |
| `logs/error_dna.json` | Crash analysis from NeuralSimulator (written on each sim run)       |
| `logs/repair_plan.json` | Planner output + annotated source window                          |

---

## Reward System (8 Signals)

| Signal          | Pass   | Fail   | What is measured                              |
|-----------------|:------:|:------:|-----------------------------------------------|
| `syntax`        | +2.0   | −10.0  | `ast.parse()` — hard gate                     |
| `execution`     | +1.0   |  −5.0  | `exec()` in sandbox without raising           |
| `ghost_pass`    | +1.0   |  −1.0  | Target function is callable after exec        |
| `structure`     |  0.0   |  −2.0  | ≥ 60% of original AST nodes preserved        |
| `import_safety` |  0.0   | −3.0ea | No unauthorized imports added                 |
| `semantic`      | +1.0   |   0.0  | `final_result` matches expected (MSE)         |
| `crash_fix`     | +2.0   |   0.0  | Original crashed; fix runs cleanly            |
| `memory_usage`  | +1.5   |  −0.5  | **RLHF**: memory hint used + outcome tracked  |

**Grades:** PASS ≥ 3.0 | WARN 0–2.9 | FAIL < 0 → retry

---

## Long-term Memory

`core/memory.py` indexes every successful heal by `error_type::crash_function`.
On a new crash it injects the proven past fix as a compressed hint into the LLM prompt.

```
### MEMORY HINT  (proven fix from past heal — high confidence)
Past grade     : PASS  (reward +5.50)
Past hypothesis: Division by zero. Suspected zero divisor: 'time_delta'.
Past strategy  : Add a guard before line 12 that raises ValueError when time_delta is zero.
```

---

## Build Mode

```bash
# Session (interactive)
NeuralSpine > build a flask REST API with SQLite user auth

# Direct
python run.py --build "a flask REST API with user auth"
python run.py --build "a CLI batch file renamer" --output my_renamer
```

Projects are written to `../projects/<name>/` — **one level above the framework root**,
in a safe isolated location. Each project gets a `build_plan.json` manifest.

Supported project types detected automatically:
`flask` · `fastapi` · `cli` · `script` · `class_lib` · `data`

---

## Training Data Export

```bash
python -m core.mutations               # stats + export all
python -m core.mutations --stats       # success rate, avg reward, memory assist rate
python -m core.mutations --export      # export all to logs/training_data.jsonl
python -m core.mutations --export --pass  # PASS-only (highest quality)
```

---

## Dependencies

```
# Core (pip install)
debugflow          # HUD visualization + SpineLink telemetry
context-stream     # Live project scanning + file intent indexing

# LLM inference (choose one)
llama-cpp-python   # CPU mode (default)
# For Vulkan:
# CMAKE_ARGS="-DGGML_VULKAN=on" pip install llama-cpp-python --force-reinstall --no-cache-dir

# Optional
torch              # tensor shape reporting in NeuralSimulator
boto3              # AWS S3 cloud sync
```

No dependency is hard-required. Every integration degrades gracefully to stub mode.
