# Mission template: Factor Base Cartographer

## Factor-base problem

For `q = 2^n`, choose `V`, a `k`-dimensional subspace over `F_2`, with `|V| = 2^k` and `k = ceil(n/m)`. The baseline is the polynomials of degree below `k` in the field generator. Alternatives may change the basis or subspace, but must preserve dimension and make the decomposition system explicit.

Under the paper's random-mapping heuristic, the approximate chance that a `t`-factor decomposition exists is

`P(n,m,t,k) ≈ 2^(t*k - n) / t!`

in the regime where this value is small; the fuller approximation is `1 - exp(-|V|^t/(q*t!))`. Show which approximation you use. The relation collection target is approximately `|V| = 2^k` relations, not an unlimited number of duplicate rows.

## Research directions

- Compare low-degree and deterministic mixed-basis subspaces at fixed `n,m,t,k`.
- Optimize expected successful decompositions per unit time rather than probability alone.
- Track relation rank and duplicate structure early; `2^k` collected rows do not imply rank `2^k`.
- Study whether a subspace makes Weil-descent polynomials sparser, changes degree, or only changes representation cost.
- Consider `t < m`: success probability falls, but the paper reports dramatic decreases in solving time for some small cases.

## Minimum experiment contract

Use at least two fixed small parameter sets, fixed field polynomials, deterministic seeds, and the same decomposition solver. Report `n,m,t,k`, `|V|`, theoretical probability, attempted systems, successful systems, unique relations, relation rank, wall time, and peak memory. A winning subspace must improve relation yield or total cost without reducing final rank or correctness.
