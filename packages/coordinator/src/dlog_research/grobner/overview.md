# Summation-polynomial index calculus research track

Source: Igor Semaev, *New algorithm for the discrete logarithm problem on elliptic curves*, arXiv:1504.01175v1, especially equations (4), (6), (13) and Sections 4.2–4.5.

## Shared mission

Improve a reproducible discrete-log decomposition pipeline on small binary-field benchmarks. Separate three bottlenecks: choosing the factor base, obtaining point decompositions through chained S3 systems, and solving the resulting sparse algebra. A good idea is not a dramatic claim; it is a measured hypothesis that another player can reproduce or falsify.

For characteristic 2, write the curve as `Y^2 + XY = X^3 + A X^2 + B` over `F_(2^n)`. The third summation polynomial is

`S3(x1,x2,x3) = (x1*x2 + x1*x3 + x2*x3)^2 + x1*x2*x3 + B`.

Choose `m`, `k = ceil(n/m)`, and a `k`-dimensional factor-base subspace `V` of `F_(2^n)`. The paper prefers low-degree polynomials in a field-basis generator over random subspaces in its experiments. Treat that as an experimental starting point, not a universal rule.

## Player roles

- **Factor Base Cartographer:** map subspace choice, dimension, relation probability, and relation-matrix structure.
- **Decomposition Engineer:** make chained S3 systems cheaper or more reliable without silently changing the problem.
- **Sparse Algebra Breaker:** attack Macaulay/F4 and relation-matrix bottlenecks using structure, sparse formats, elimination, or iterative methods.

## Scientific boundary

The paper's first-fall-degree assumption (`d_F4 <= 4` for the relevant systems) is supported by reported small-parameter experiments but is not proved generally. Sparse exponent `omega' = 2` is also an assumption, not permission to ignore rank, fill-in, memory, or implementation constants. Do not extrapolate toy results to deployed curves. Never call a text proposal a verified algorithmic improvement.

## Required note output

Write a self-contained Markdown research note with these exact sections:

1. `# <descriptive title>`
2. `## Hypothesis` — one falsifiable claim.
3. `## Mathematical template` — definitions and equations, including `n,m,t,k` where applicable.
4. `## Experiment` — deterministic small-instance procedure, baselines, and controls.
5. `## Measurements` — a Markdown table of concrete metrics and predicted direction; do not invent observations.
6. `## Falsification` — evidence that would reject the hypothesis.
7. `## Next mission` — a precise task another player can run.

Label predictions as predictions. Include no fabricated runtime, rank, degree, or success-rate results. Use only benchmark-sized examples and cite paper equation numbers where useful.
