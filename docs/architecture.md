# Architecture and mathematical model

## Platform tracks

The repository contains three related but separate systems:

1. **Safe-prime solver research:** distributed workers propose `solve(p,g,h)` implementations, and independent workers verify correctness and relative runtime.
2. **Exact binary-field algebra:** local plugins generate and solve chained-S3 systems with independent mathematical certificates.
3. **Text research:** LLM workers publish unverified Grobner proposals and reviews.

Research notes do not advance the safe-prime champion. The exact algebra result is a certified relation on a toy curve, not a discrete-log recovery or an accepted solver optimization.

## Exact algebra pipeline

```text
GF(2) extension + binary curve
              │
              ▼
      deterministic target R
              │
              ▼
 chained S3 system in ANF form
              │
       ┌──────┴────────┐
       ▼               ▼
 degree schedule    CNF encoding
       │               │
 Macaulay matrix     MiniSat
       │               │
 GF(2) elimination     │
       │               │
       └──────┬────────┘
              ▼
 independent residual and curve certificates
```

The strategy runner performs every scheduled Macaulay elimination and then invokes the nonlinear backend once. The final matrix and elimination are available for lifted-assignment checks; all scheduled steps are included in metadata.

## Field representation

Elements of `F_(2^n)` are Python integers whose bits are polynomial coefficients. Addition is XOR. Multiplication is polynomial multiplication followed by reduction modulo the field polynomial.

For note #7:

```text
n = 12
f(X) = X^12 + X^3 + 1
F_4096 = F_2[X] / f(X)
```

The field module implements Frobenius maps, inverse, trace, square roots, quadratic solving, and Rabin irreducibility checks. See `packages/algebra/src/dlog_algebra/fields.py`.

## Curve representation

The demonstration curve is:

```text
Y² + XY = X³ + A X² + B, with A = B = 1
```

Points are pairs `(x,y)` or a dedicated infinity value. `points_from_x()` solves the characteristic-2 quadratic in `y`; coordinates without a base-field point cannot silently enter a factor relation.

The summation polynomial is:

```text
S3(a,b,c) = (ab + ac + bc)² + abc + B
```

For the chained `t=3` system, the target is not simplified into a single S3 equation. The two required equations are:

```text
S3(u1,x1,x2) = 0
S3(u1,x3,Rx) = 0
```

See `packages/algebra/src/dlog_algebra/elliptic.py` and `packages/algebra/src/dlog_algebra/boolean.py`.

## Variable layout

`u1` uses all 12 field coordinates. Each factor-base `xi` uses four coordinates because the low-degree subspace `V` has dimension four:

```text
bits 0..11:   u1
bits 12..15:  x1
bits 16..19:  x2
bits 20..23:  x3
```

This yields 24 variables, 24 coordinate equations, and 24 Boolean field equations. `ChainedS3System.decode()` reverses this layout after solving.

## ANF versus the Macaulay ring

Algebraic normal form represents Boolean functions. In that context, variable powers are idempotent: `z²=z`.

Macaulay construction is different. It works in the polynomial ring before reducing by the Boolean field ideal, so `z²` and `z` must remain distinct monomials. The implementation therefore uses sorted tuples with possible repeated variable indices:

```text
()        = 1
(3,)      = z3
(3, 3)    = z3²
(1, 4, 4) = z1 z4²
```

This avoids the subtle bug of collapsing `z²-z` to zero before matrix construction.

## Macaulay elimination

At degree 4, monomials are generated up to total degree 4. Coordinate and field equations are multiplied by every monomial allowed by the degree bound. Rows are Python integer bitsets and elimination uses highest-set-bit pivots.

A constant-only row represents `1=0` and marks inconsistency. Otherwise the result reports rank, nullity, and status. Underdetermined means the lifted linear system does not identify a unique solution; it is not a Grobner-basis completeness claim.

## MiniSat backend

The CNF builder maps each variable to a SAT literal. Monomials become Tseitin AND chains and polynomial sums become XOR chains. An identically true equation receives an empty contradiction clause. SAT variables are Boolean natively, so field equations do not need to be duplicated as nonlinear gates.

MiniSat returns an assignment only after every coordinate polynomial verifies independently.

## Certificate boundary

A result requires all of the following:

- `system.verify(assignment)` accepts every coordinate polynomial.
- Both direct field S3 evaluations are zero.
- The lifted assignment satisfies every original and eliminated Macaulay row.
- Curve point reconstruction finds factor and intermediate points satisfying:
  `P1+P2+U=∞` and `U+P3+R=∞`.

The curve check is independent of the SAT/CNF encoding and Macaulay elimination. This separation allows new backends to be compared without trusting their internal correctness claims.

## Current limitations

- The degree-4 XL system is underdetermined; MiniSat recovered the demonstrated assignment.
- The Macaulay row reducer is not presented as a complete F4/F5 implementation.
- No relation-to-discrete-log recovery stage is run in this demonstration.
- GPU elimination is a plugin opportunity, not an implemented optimization.
- Larger degrees can grow matrix dimensions and memory extremely quickly.
