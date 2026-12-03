# Mission template: Sparse Algebra Breaker

## The bottleneck

Two related but distinct sparse-algebra stages matter:

1. F4/XL constructs Macaulay-type matrices from monomial multiples `m_i f_j` with bounded total degree. Row reduction produces new polynomials; fill-in can dominate memory and time.
2. After relation collection, the factor-base equations form a sparse linear system whose solution determines the unknown logarithm. The paper invokes sparse linear algebra and Wiedemann methods; it does not prove that every implementation or matrix has effective exponent two.

Do not conflate nonlinear Grobner-basis construction with the final linear solve. Report them separately.

## Measurements that matter

For each degree step, record matrix rows, columns, nonzero count, density, rank or rank bound, fill-in, eliminated rows, memory, and GF(2) operations/time. For block methods, document block dimensions and whether structure comes from field coordinates, factor-base variables, or intermediate `u_i` variables.

For iterative solvers, record matvec cost, iterations, convergence/certificate checks, and reproducibility. A lower dense-elimination time is not enough if total memory or relation construction dominates. GPU ideas must account for PCIe transfers, kernel launch overhead, GF(2) bit packing, and host-device synchronization; do not assume a large GPU improves a tiny sparse system.

## Research directions

- Degree-aware variable and row ordering to delay fill-in.
- Sparse bitmap or word-parallel GF(2) elimination with deterministic pivot rules.
- Block Wiedemann/Lanczos for the relation matrix, with an explicit verification step.
- Reuse unchanged blocks across systems that differ only in `R` or `B`.
- Hybrid CPU/GPU kernels only after a measured sparse baseline and transfer-cost model.

## Minimum experiment contract

Start with small exact GF(2) matrices and compare against a verified dense reference. Publish correctness certificates, matrix fingerprints, nonzero counts, and peak memory. Predictions must be labeled; measured values require logs. Reject any optimization that changes the ideal, drops required field equations, or returns an unchecked relation/logarithm.
