"""
PromptBuilder — centralised LLM prompt construction for NeuralSpine.

Functions
---------
  repair_prompt          Full-file repair (large files — complete code in, complete code out)
  surgical_repair_prompt Surgical repair (extract crash fn → fix fn → stitch back)
  plan_hint              ### PLANNER INTELLIGENCE block (planner._build_prompt_hint)
  build_file_prompt      Per-file scaffold prompt (builder._call_llm)
"""

from typing import Dict, List, Optional


# ── Full-file repair prompt (engine — fallback / small files) ─────────────────

def repair_prompt(
    current_code:   str,
    compressed_ctx: str,
    telemetry:      str,
    error_dna_str:  str,
    planner_block:  str = "",
    memory_block:   str = "",
) -> str:
    return f"""### ROLE
You are a Senior Python Engineer performing a surgical code repair.
{planner_block}{memory_block}
### COMPRESSED PROJECT CONTEXT
{compressed_ctx}

### LIVE TELEMETRY
{telemetry}

### ERROR DNA
{error_dna_str}

### ORIGINAL CODE (complete file)
{current_code}

### INSTRUCTIONS
1. Fix ONLY the bug identified in ERROR DNA.
2. Return the COMPLETE corrected file — do not truncate or summarise.
3. Do NOT rename any public function, class, or module-level variable.
4. Output ONLY valid Python inside triple backticks.

```python
"""


# ── Surgical repair prompt (engine — preferred for large files) ───────────────

def surgical_repair_prompt(
    fn_source:     str,
    fn_name:       str,
    error_dna_str: str,
    planner_block: str = "",
    memory_block:  str = "",
) -> str:
    """
    Ask the LLM to fix ONE function only.

    The engine will stitch the returned function back into the original file,
    so the LLM never needs to see or return the full file.
    Token cost: proportional to the crashing function, not the whole codebase.
    """
    return f"""### ROLE
You are a Senior Python Engineer performing a SURGICAL single-function repair.
{planner_block}{memory_block}
### ERROR DNA
{error_dna_str}

### BROKEN FUNCTION  ← this is the ONLY thing you need to fix
```python
{fn_source}
```

### INSTRUCTIONS
1. Fix ONLY the bug identified in ERROR DNA within `{fn_name}()`.
2. Return ONLY the corrected `{fn_name}()` function — no wrapper, no other code.
3. Do NOT rename the function or change its public signature.
4. Do NOT add new top-level imports — they already exist in the file.
5. Preserve all existing docstrings and comments unless they describe the bug.
6. Output ONLY valid Python inside triple backticks.

```python
"""


# ── Planner hint block (planner._build_prompt_hint) ──────────────────────────

def plan_hint(
    diagnosis:     Dict,
    matched_rules: List[str],
    source_window: Dict,
) -> str:
    import re
    lines = [
        "### PLANNER INTELLIGENCE  (pre-computed — trust this over your priors)",
        f"Error type     : {diagnosis['error_type']}  [{diagnosis['severity']}]",
        f"Crash function : {diagnosis['crash_function']}()",
        f"Crash line     : {diagnosis['crash_line']}  →  `{diagnosis['crash_line_content']}`",
        f"Hypothesis     : {diagnosis['hypothesis']}",
        f"File intent    : {diagnosis['file_intent']}",
        f"Function intent: {diagnosis['function_intent']}",
        "",
        "### REPAIR STRATEGY  (follow this exactly)",
        diagnosis["repair_strategy"],
    ]

    if diagnosis.get("suggested_guard"):
        lines += ["", "### SUGGESTED GUARD  (adapt variable names to match actual code)"]
        lines += [f"    {ln}" for ln in diagnosis["suggested_guard"].splitlines()]

    if matched_rules:
        lines += ["", "### APPLICABLE FOUNDATION RULES  (non-negotiable constraints)"]
        for rule in matched_rules:
            clean = re.sub(r"^[\d\.\-\*\s]+", "", rule).strip()
            if clean:
                lines.append(f"  • {clean}")

    lines += ["", "### CRASH SOURCE WINDOW  (>>> marks the crashing line)"]
    lines += source_window.get("lines", [])

    return "\n".join(lines)


# ── Build file prompt (builder) ───────────────────────────────────────────────

def build_file_prompt(plan: Dict, file_spec: Dict, generated: Dict[str, str]) -> str:
    ctx_blocks = []
    for dep in file_spec.get("context_files", []):
        if dep in generated:
            ctx_blocks.append(
                f"### ALREADY GENERATED: {dep}\n```python\n{generated[dep]}\n```"
            )
    ctx_section = "\n\n".join(ctx_blocks) if ctx_blocks else "No files generated yet."

    return f"""### ROLE
You are a Senior Python Engineer scaffolding a new project.

### PROJECT
Name        : {plan['project_name']}
Type        : {plan['type_label']}
Description : {plan['description']}

### YOUR TASK
Generate the file:  {file_spec['path']}
Role of this file:  {file_spec['role']}

### CONTEXT (already generated files — maintain consistency)
{ctx_section}

### INSTRUCTIONS
1. Write complete, production-quality Python — no placeholders, no TODOs.
2. Include docstrings on every class and public function.
3. Add proper error handling with try/except where I/O or external calls occur.
4. Use only the standard library and packages referenced in context files.
5. Output ONLY the file content inside triple backticks — nothing else.

```python
"""
