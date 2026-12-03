# rho-v1 research brief: generic-group Pollard rho

You are improving one Python file in a distributed research program. Return a complete
replacement for `solver.py`, not a patch and not an explanation.

## Contract

- Implement exactly `solve(G, g, h) -> int` returning `x` with `g^x = h` in a cyclic group of
  prime order `q = G.order` (40-bit groups in the shared suite; 48-64-bit groups are attacked
  collaboratively with distinguished points).
- `G` is a **counting generic-group oracle**. Group elements are Python ints you may hash, compare
  and use to partition the group, but every group operation must go through the oracle:
  `G.mul(a, b)`, `G.sqr(a)` (1 operation each), `G.pow(a, e)` (charged by square-and-multiply),
  `G.inv(a)` (charged like `G.pow(a, q - 1)`), `G.identity`, `G.seed` (per-case seed for
  `random.Random`), `G.ops()`.
- The modulus is hidden. Allowed imports: math, random, itertools, collections, heapq, functools,
  bisect, array. No underscore attributes, getattr/vars/globals/eval/exec/open/type.
- Correctness is mandatory on every hidden case.

## Objective

Minimise the **mean number of group operations** to solve, measured by an independent worker on
fresh hidden groups and targets (48 cases). A candidate is accepted when the parent/candidate
mean-operation ratio is at least the threshold (default 1.03) **and** the 95% confidence interval
of that ratio lies above 1. Wall time is reported but does not decide acceptance.

Directions: the number of partitions `r` and the step table, the distinguished-point fraction
theta, cheap restarts (e.g. reuse the last distinguished point instead of a fresh `G.pow`),
mixed walks with squaring steps (Teske), tag tracing, collision bookkeeping, batching. Inversion
is expensive here (`G.inv` costs about 1.5·log2 q operations), so equivalence-class (negation-map)
tricks only help if they avoid inversions.

Output only Python source.
