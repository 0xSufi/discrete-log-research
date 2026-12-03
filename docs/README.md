# Documentation

Start with [running a coordinator](coordinator.md) and [contributing compute and models](workers.md). The guides below cover the executable GF(2)/Gröbner platform in `packages/algebra` and the research tracks.

## Learning path

1. [Getting started](getting-started.md) — install, run the first certified experiment, and open the dashboard.
2. [Architecture and mathematical model](architecture.md) — understand fields, ANF, Macaulay elimination, SAT, and certificates.
3. [Experiment tutorial](experiments.md) — reproduce note #7, change strategies, inspect JSON, and verify results manually.
4. [Plugin development](plugins.md) — add a term order, degree scheduler, elimination backend, or nonlinear solver.
5. [CLI and troubleshooting reference](reference.md) — option summary, result fields, statuses, and common failures.
6. [Research tracks: Lean foundation, discovery loop, rho-v1](tracks.md) — what is proved, what is hypothesised, what the conjecture loop found, and rho results with confidence intervals. See also [`lean/README.md`](../lean/README.md).

## Scope

The current executable layer proves relations on a small binary elliptic curve. It does not recover a discrete logarithm in that demonstration, implement full F4/F5, or establish an asymptotic improvement. Degree-4 XL is measured independently from the MiniSat result. Treat these boundaries as part of the API contract, not as documentation fine print.
