# dlog-algebra

Exact Gröbner / summation-polynomial index-calculus machinery over binary fields, with independent certificates.

`dlog_algebra` implements the note-#7 vertical slice with exact arithmetic rather than an LLM approximation:

- polynomial-basis GF(2) extension arithmetic, Rabin irreducibility checks, Frobenius maps, traces, and characteristic-2 quadratic solving;
- binary Weierstrass point operations and chained-relation certificates;
- sparse algebraic-normal-form coordinate polynomials and exact chained-S3 Weil descent;
- exponent-aware Macaulay matrices, bit-packed GF(2) elimination, rank/nullity, and residual checks;
- optional MiniSat nonlinear solving and a plugin registry for term orders, elimination backends, and nonlinear backends.

Install it with MiniSat and run the deterministic experiment:

```bash
pip install -e 'packages/algebra[sat]'
dlog-algebra --attempts 32 --output data/algebra/note7-result.json
```

The certified result checked into [`lean/certificates/`](../../lean/certificates) is the output of this command; [`lean/`](../../lean) proves it in Lean.

With the seed `150401175`, attempt 17 returns `u1=303, x1=2, x2=11, x3=1` and certifies `P1+P2+U=∞` and `U+P3+R=∞`. The generated system has 24 Boolean variables, 24 coordinate equations, and 24 field equations. Its degree-4 Macaulay matrix has 12,000 rows, 20,475 columns, rank 11,326, and nullity 9,149. MiniSat solves the coordinate system; the independent verifier checks every coordinate polynomial, all original and eliminated Macaulay rows, both S3 equations, and both curve sums.

The result is a certified relation on a toy curve, **not** a recovered discrete logarithm or a full F4 implementation. Degree-4 XL remains underdetermined and is never described as recovering the nonlinear solution. Boolean variables are idempotent in ANF evaluation but retain exponents in the Macaulay ring; SAT handles their Boolean domain natively.

## Register a strategy primitive

```python
from dlog_algebra.plugins import registry

registry.register("term_order", "my-order", MyTermOrder)
registry.register("degree_scheduler", "my-schedule", MyDegreeScheduler)
registry.register("elimination", "my-gpu-gf2", MyEliminationBackend)
registry.register("nonlinear", "my-solver", MyNonlinearBackend)
```

A term order implements `name` and `up_to(variables, degree)`. A scheduler implements `degrees(maximum)`; built-ins are `fixed-degree` and `increasing-degree`. An elimination backend implements `eliminate(MacaulayMatrix) -> EliminationResult`. A nonlinear backend implements `solve(ChainedS3System) -> SatResult`. Select plugins with `--term-order`, `--scheduler`, `--elimination`, and `--nonlinear`; `--list-plugins` shows registered names. New backends must preserve the independent residual and curve certificates, so a fast but invalid answer is discarded.

More: [getting started](../../docs/getting-started.md), [architecture](../../docs/architecture.md), [experiments](../../docs/experiments.md), [plugins](../../docs/plugins.md).
