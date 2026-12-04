/-!
# Prime-field (F_p) quantities for the discovery loop

The F_p counterpart of `Semaev.Finite`, mirroring `dlog_discovery/primefield.py` exactly:
the field is `F_p` for an explicit prime literal, the curve is `y² = x³ + x + 1`, the factor
base of dimension `k` is the interval `{2, ..., 2^k}` of candidate x-coordinates, and `S₃` is
Semaev's summation polynomial for short Weierstrass curves.  Convention (shared with Python):
when `S₃` degenerates to the zero polynomial in `x₃` (possible only when `x₁ = x₂` and
`x₁³ + x₁ + 1 ≡ 0 mod p`), it contributes no targets.

This module is deliberately core-only (no Mathlib): conjecture checks import just this file,
so they build in seconds.
-/

namespace Semaev.FiniteP

/-- `a^e mod p` by square-and-multiply over the low 24 bits.  Every exponent used here is
`(p−1)/2`, `p−2` or similar with `p < 2^17`, so 24 bits suffice; the guard keeps the function
total and honest for larger inputs by falling back to 0 (never produced for valid instances). -/
def powMod (p a e : Nat) : Nat :=
  if e ≥ 2 ^ 24 then 0 else
  let step := fun (s : Nat × Nat) (i : Nat) =>
    (if e.testBit i then s.1 * s.2 % p else s.1, s.2 * s.2 % p)
  ((List.range 24).foldl step (1 % p, a % p)).1

/-- `x` is the x-coordinate of a point of `y² = x³ + x + 1` over `F_p`
(Euler's criterion, exactly as the Python `liftable`). -/
def liftable (p x : Nat) : Bool :=
  let rhs := (x ^ 3 + x + 1) % p
  rhs == 0 || powMod p rhs ((p - 1) / 2) == 1

/-- The interval factor base `{2, ..., 2^k}`. -/
def intervalFB (k : Nat) : List Nat := List.range' 2 (2 ^ k - 1)

/-- The field prime for size parameter n (least prime ≥ 2^n; same table as the Python
`smallest_prime_at_least`); 0 outside 8..16. -/
def primeOf : Nat → Nat
  | 8 => 257
  | 9 => 521
  | 10 => 1031
  | 11 => 2053
  | 12 => 4099
  | 13 => 8209
  | 14 => 16411
  | 15 => 32771
  | 16 => 65537
  | _ => 0

/-- `|V|` for the interval factor base. -/
def fpFbSize (k : Nat) : Nat := 2 ^ k - 1

/-- A square root of `v` mod `p`, if one exists (least such root; the pair `{r, p − r}` is
what the root set of a quadratic sees, so the choice is immaterial). -/
def sqrtMod (p v : Nat) : Option Nat :=
  (List.range p).find? (fun r => r * r % p == v)

/-- Roots in `x₃` of `A x₃² + B x₃ + C ≡ 0 (mod p)`, `A B C < p`, mirroring the Python
`decomp2_count` inner loop: the degenerate `A = B = 0` case yields no roots. -/
def quadRoots (p A B C : Nat) : List Nat :=
  if A = 0 then
    if B = 0 then [] else [((p - C) % p * powMod p B (p - 2) % p)]
  else
    let disc := (B * B % p + 4 * p - (4 * (A * C % p)) % p) % p
    match sqrtMod p disc with
    | none => []
    | some r =>
      let inv2a := powMod p (2 * A % p) (p - 2)
      [((p - B % p + r) % p) * inv2a % p, ((p - B % p + (p - r) % p) % p) * inv2a % p]

/-- Coefficients of Semaev's `S₃` for `y² = x³ + x + 1` as a polynomial in `x₃`, reduced
mod `p`: `S₃ = A x₃² + B x₃ + C`.  The middle coefficient is negative in `Int`; computed here
via `Int` to avoid truncated subtraction. -/
def s3Coeffs (p x₁ x₂ : Nat) : Nat × Nat × Nat :=
  let x₁ : Int := x₁
  let x₂ : Int := x₂
  let pz : Int := p
  let A := Int.emod ((x₁ - x₂) ^ 2) pz
  let B := Int.emod (-2 * ((x₁ + x₂) * (x₁ * x₂ + 1) + 2)) pz
  let C := Int.emod ((x₁ * x₂ - 1) ^ 2 - 4 * (x₁ + x₂)) pz
  (A.toNat, B.toNat, C.toNat)

/-- `#{x₃ liftable | ∃ x₁ x₂ ∈ V liftable, S₃(x₁, x₂, x₃) = 0}` over `F_p`.
Python iterates unordered pairs; the root set of `(x₁, x₂)` equals that of `(x₂, x₁)`, so the
deduplicated count over all ordered pairs is the same. -/
def fpDecomp2Count (p : Nat) (V : List Nat) : Nat :=
  let els := V.filter (liftable p)
  let targets := els.flatMap fun x₁ => els.flatMap fun x₂ =>
    let (A, B, C) := s3Coeffs p x₁ x₂
    (quadRoots p A B C).filter (liftable p)
  targets.eraseDups.length

end Semaev.FiniteP
