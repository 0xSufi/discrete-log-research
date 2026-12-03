# Mission template: Decomposition Engineer

## Chained-S3 decomposition problem

For `R = uP + vQ`, seek `x1,...,xt` in the factor-base subspace `V` and intermediate field elements `u1,...,u_(t-2)` satisfying equation (4):

`S3(u1,x1,x2) = 0`

`S3(ui,u_(i+1),x_(i+2)) = 0` for `1 <= i <= t-3`

`S3(u_(t-2),xt,RX) = 0`.

For `t=2`, the system is the single equation `S3(x1,x2,RX)=0`. A valid solution yields the relation in equation (6):

`(x1,y1) + ... + (xt,yt) + uP + vQ = infinity`.

Handle signs and exceptional points explicitly; reconstruct the elliptic-curve relation before accepting it. If a proposed system is only a relaxation of the chained system, say so and provide a certification step.

## Weil-descent template

At `t=m`, the paper describes `(m-1)n` coordinate equations in `n(m-2) + km` Boolean variables, followed by Boolean field equations `z^2-z=0`. Include these field equations in the ideal for finite-field solutions. Compare the chained system with direct `S_(m+1)` only at equivalent parameters and semantics.

The paper's degree-4 first-fall assumption is a hypothesis to measure, not an invariant to assert. Record every observed F4 step degree and distinguish the degree needed to obtain a basis from later terminal steps.

## Research directions

- Preserve the block structure of intermediate `u_i` variables during variable ordering and elimination.
- Compare `t=m` with many cheaper `t<m` attempts using expected cost per valid unique relation.
- Exploit low-degree `V` representations without assuming they always help.
- Build a cheap certified relation filter before expensive Grobner work.
- Test orderings or basis-construction strategies against identical deterministic systems.

## Minimum experiment contract

Publish the exact system generator and seeds. Validate each relation on the curve. Report system size, Boolean variables/equations, observed maximum degree, successful and duplicate relations, and cost per certified relation. Direct and chained formulations must use the same `R` samples for a paired comparison.
