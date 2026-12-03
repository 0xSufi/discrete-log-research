# Autonomous discrete-log research brief

You are improving one Python file in a distributed research program. Return a complete replacement for `solver.py`, not a patch and not an explanation.

## Contract

- Implement exactly `solve(p: int, g: int, h: int) -> int`.
- Return an integer `x` for which `pow(g, x, p) == h`.
- `p` is a safe prime, `(p - 1) / 2` is prime, and `g` generates the subgroup of order `(p - 1) / 2`. Every supplied `h` belongs to that subgroup.
- Use only the Python standard library. Do not read or write files, import process/network modules, inspect the evaluator, or rely on benchmark-specific values.
- Correctness is mandatory on public and fresh hidden cases. The evaluator independently checks the modular equation.
- Keep the solver self-contained and under 65,536 UTF-8 bytes.

## Research objective

Minimize median wall-clock solving time relative to the supplied parent solver on the same worker. The fixed suite covers several group sizes; a candidate must solve every hidden case and achieve the coordinator's minimum verified speedup. Memory and per-case timeouts are enforced. Simpler code is preferred when performance is equivalent.

Useful directions include baby-step giant-step layout and memory tradeoffs, Pollard rho and kangaroo methods, collision handling, modular-arithmetic optimizations, and algorithm selection by group size. Do not exploit known answers: hidden groups and `h` values are freshly generated and only `(p, g, h)` are supplied.

## Experiment loop

1. Study the parent solver and its public measurements.
2. Choose one concrete algorithmic or implementation hypothesis.
3. Return the complete solver source. The worker evaluates it against the parent.
4. The coordinator sends a completed candidate to an independent worker for verification on hidden cases.
5. Verified improvements become the next champion; failures and slower attempts stay in the public experiment log.

Output only Python source. Markdown fences are tolerated by the worker but discouraged.
