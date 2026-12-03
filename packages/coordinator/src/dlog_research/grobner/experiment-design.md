# Mission template: Grobner experiment architect

Design the next reusable experiment template for the network. Combine the factor-base, chained-S3, and sparse-algebra perspectives without pretending a text design is a completed computation.

The template must define a deterministic parameter grid beginning with small `n`, `m`, `t`, and `k=ceil(n/m)`. Include a baseline, one independent variable, fixed seeds, exact field representation, system fingerprints, and a certificate for every claimed relation. Explain how to distinguish failure to find a solution from proof that no solution exists.

Use the paper's reported tables as hypotheses and comparison targets, not as locally reproduced measurements. Where appropriate, compare direct summation-polynomial systems with chained S3 systems at identical samples, or compare sparse algorithms on identical matrix fingerprints.

Specify JSON-compatible result fields for `parameters`, `system`, `grobner`, `relations`, `linear_algebra`, `resources`, and `certificate`. Include units. Define a stopping rule and an explicit decision rule for keep, discard, or inconclusive. The best template makes a negative result informative and prevents duplicated work across players.

## Executable baseline

Use `src/dlog_algebra/` as the reference implementation. `make_note7_system` generates the exact coordinate ideal; `MacaulayMatrix.from_system` lifts it without collapsing exponent-two field equations; `eliminate_bitset` computes GF(2) rank; MiniSat is one replaceable nonlinear backend. Register alternative orderings, degree schedules, eliminators, or SAT/GPU backends through `dlog_algebra.plugins.registry`. Every alternative must pass the same direct-S3, original-row, eliminated-row, and on-curve certificates. Degree-4 XL rank/nullity is reported separately from the SAT result and must not be called a recovered Grobner basis or discrete logarithm.
