# Foundation Rules — NeuralSpine

These rules are injected into every repair prompt as hard constraints.
The LLM must treat them as non-negotiable. The RepairPlanner also indexes
them by keyword tag to match the most relevant rules to each error type.

---

## RULE-SET 1: Output Contract

**Tags: output, contract, format, patch**

1. Return the **complete corrected file** — never a partial snippet or diff.
2. Output only valid Python inside triple backticks: ```python ... ```
3. Preserve all original docstrings, module-level comments, and `__all__` declarations.
4. Do not rename any public function, class, or module-level variable.
5. Do not reorder top-level definitions unless the reordering directly fixes the bug.

---

## RULE-SET 2: Safety Constraints

**Tags: safety, structure, deletion, import, syntax**

1. **No mass deletion**: a repaired file must preserve at least 60% of the original AST node count.
2. **No unauthorized imports**: only add imports that are already present in the original file, or that are part of the Python standard library and directly required by the fix.
3. **Syntax validity**: every patch must pass `ast.parse()` before being applied.
4. **No silent exception swallowing**: every `except` block must log or re-raise the caught exception.
5. **No bare `except:`**: always catch a specific exception type or `Exception`.

---

## RULE-SET 3: Code Quality

**Tags: quality, docstring, naming, logging, print**

1. All functions must have a docstring explaining their purpose and parameters.
2. All I/O and arithmetic operations that can raise must be wrapped in try/except.
3. All logging must use structured calls (`logging.info`, `logging.error`) — never bare `print()` in production code.
4. Variable names must be descriptive — no single-letter names except loop indices (`i`, `j`, `k`).
5. Constants must be uppercase (`MAX_RETRIES`, `DEFAULT_TIMEOUT`).
6. Functions longer than 40 lines must be refactored into helpers — do not add more code to an already long function.

---

## RULE-SET 4: Arithmetic & Division

**Tags: zerodivision, arithmetic, division, zero, denominator**

1. Before every division operation, validate that the divisor is not zero.
2. If the divisor can legitimately be zero, raise a descriptive `ValueError` — do not silently skip or substitute a default.
3. Use guard clauses at the top of the function rather than nested conditionals.
4. Example fix for `ZeroDivisionError`:
   ```python
   if time_delta == 0:
       raise ValueError("time_delta must be non-zero to calculate velocity.")
   result = distance / time_delta
   ```
5. For optional division where zero is valid, use `or` with an explicit fallback:
   ```python
   rate = total / (count or 1)
   ```

---

## RULE-SET 5: Type Safety

**Tags: type, typeerror, isinstance, cast, none, attribute**

1. Validate input types at the top of every public function using `isinstance()`.
2. Raise `TypeError` with a descriptive message when types do not match.
3. Never call methods on a value that could be `None` without a None-guard first.
4. When casting between numeric types, use explicit `int()` / `float()` — never rely on implicit coercion.
5. Example fix for `TypeError`:
   ```python
   if not isinstance(coords, (list, tuple)):
       raise TypeError(f"coords must be a list or tuple, got {type(coords).__name__}")
   ```

---

## RULE-SET 6: Attribute & Key Access

**Tags: attributeerror, keyerror, attribute, key, dict, getattr, hasattr**

1. Before accessing `obj.attr`, verify it exists with `hasattr(obj, 'attr')` when the attribute is not guaranteed.
2. Use `dict.get(key, default)` instead of `dict[key]` when the key may be absent.
3. Prefer `getattr(obj, 'attr', default)` over bare attribute access on dynamic objects.
4. Document the expected shape of any dict parameter in the function docstring.

---

## RULE-SET 7: Index & Sequence Bounds

**Tags: indexerror, index, list, sequence, bounds, length**

1. Before indexing into a sequence, verify its length: `if len(seq) > i`.
2. Use `enumerate()` instead of manual index arithmetic in loops.
3. Prefer slicing (`seq[a:b]`) over index access when the target range is variable.
4. Empty sequence check: `if not seq:` before accessing `seq[0]`.

---

## RULE-SET 8: Import & Module Errors

**Tags: importerror, modulenotfounderror, import, dependency, optional**

1. Wrap optional third-party imports in try/except with a clear fallback or stub:
   ```python
   try:
       import torch
       _TORCH_AVAILABLE = True
   except ImportError:
       _TORCH_AVAILABLE = False
   ```
2. Never hard-import a dependency that is not in `requirements.txt`.
3. Relative imports (`from .module import X`) must only be used inside packages with an `__init__.py`.

---

## RULE-SET 9: Recursion

**Tags: recursionerror, recursion, depth, stack, base_case**

1. Every recursive function must have an explicit base case that terminates.
2. Add a depth guard parameter with a reasonable default when recursion depth is data-driven.
3. Prefer iteration over recursion for flat list traversal.
4. Example depth guard:
   ```python
   def traverse(node, depth=0, max_depth=500):
       if depth > max_depth:
           raise RecursionError(f"Max traversal depth {max_depth} exceeded.")
   ```

---

## RULE-SET 10: Value & Assertion Errors

**Tags: valueerror, assertionerror, value, assert, validate, range**

1. Replace bare `assert` statements in production code with explicit `if / raise ValueError`.
2. Validate numeric ranges at function entry with clear bounds messages:
   ```python
   if not (0 <= alpha <= 1):
       raise ValueError(f"alpha must be in [0, 1], got {alpha}")
   ```
3. Never use `assert` as a data-validation mechanism — it is disabled with `-O`.

---

## RULE-SET 11: PyTorch & Tensor Safety

**Tags: torch, tensor, device, shape, cuda, dtype, backward**

1. All tensors must be explicitly moved to the correct device with `.to(device)`.
2. Training loops must call `loss.backward()` before `optimizer.step()`.
3. Shape mismatches must be resolved without dropping batch dimensions.
4. Use `tensor.item()` when extracting scalar values for logging or Python arithmetic.
5. Wrap tensor creation in try/except to catch CUDA OOM and fall back to CPU.
6. Always call `model.train()` / `model.eval()` explicitly before the appropriate loop.

---

## RULE-SET 12: Async & Concurrency

**Tags: runtime, asyncio, await, thread, lock, concurrent**

1. Never call a coroutine without `await` inside an async context.
2. Shared mutable state accessed from multiple threads must be protected with a `threading.Lock`.
3. Use `asyncio.gather()` for parallel async tasks — do not use `asyncio.run()` inside a running event loop.
4. Always `await` or `.result()` every future before the process exits.
