import Mathlib.AlgebraicGeometry.EllipticCurve.Affine.Point
import Mathlib.Algebra.CharP.Two

/-!
# Semaev's third summation polynomial on binary curves

Reference: I. Semaev, *New algorithm for the discrete logarithm problem on elliptic curves*,
arXiv:1504.01175v1, Section 4.5, equation (13):

  `S₃(x₁, x₂, x₃) = (x₁x₂ + x₁x₃ + x₂x₃)² + x₁x₂x₃ + B`

for the curve `Y² + XY = X³ + AX² + B` over a field of characteristic 2.  This is the same
polynomial as `BinaryCurve.s3` in `src/dlog_algebra/elliptic.py`.

We reuse Mathlib's `WeierstrassCurve` and its affine group law; nothing about the group law is
redefined here.
-/

set_option linter.unusedSectionVars false

namespace Semaev

open WeierstrassCurve WeierstrassCurve.Affine

variable {F : Type*} [Field F]

/-- The binary curve `Y² + XY = X³ + AX² + B`, i.e. `a₁ = 1, a₂ = A, a₃ = a₄ = 0, a₆ = B`. -/
def binaryCurve (A B : F) : WeierstrassCurve F := ⟨1, A, 0, 0, B⟩

/-- The binary curve viewed in affine coordinates (Mathlib's `toAffine`). -/
abbrev E (A B : F) : Affine F := (binaryCurve A B).toAffine

/-- Semaev's third summation polynomial for binary curves, eq. (13) of arXiv:1504.01175. -/
def S3 (B x₁ x₂ x₃ : F) : F := (x₁ * x₂ + x₁ * x₃ + x₂ * x₃) ^ 2 + x₁ * x₂ * x₃ + B

/-- `S₃` is symmetric: invariant under the transposition of the first two arguments. -/
theorem S3_swap12 (B x₁ x₂ x₃ : F) : S3 B x₁ x₂ x₃ = S3 B x₂ x₁ x₃ := by
  unfold S3; ring

/-- `S₃` is symmetric: invariant under the transposition of the last two arguments. -/
theorem S3_swap23 (B x₁ x₂ x₃ : F) : S3 B x₁ x₂ x₃ = S3 B x₁ x₃ x₂ := by
  unfold S3; ring

/-- `S₃` is a symmetric polynomial: invariant under every permutation of its three arguments
(the two transpositions above generate `S₃`; here all six orderings are listed). -/
theorem S3_symmetric (B x₁ x₂ x₃ : F) :
    S3 B x₁ x₂ x₃ = S3 B x₁ x₃ x₂ ∧ S3 B x₁ x₂ x₃ = S3 B x₂ x₁ x₃ ∧
    S3 B x₁ x₂ x₃ = S3 B x₂ x₃ x₁ ∧ S3 B x₁ x₂ x₃ = S3 B x₃ x₁ x₂ ∧
    S3 B x₁ x₂ x₃ = S3 B x₃ x₂ x₁ := by
  refine ⟨?_, ?_, ?_, ?_, ?_⟩ <;> (unfold S3; ring)

lemma equation_E_iff (A B x y : F) :
    (E A B).Equation x y ↔ y ^ 2 + x * y = x ^ 3 + A * x ^ 2 + B := by
  rw [equation_iff]
  simp [binaryCurve]

lemma negY_E (A B x y : F) : (E A B).negY x y = -y - x := by
  simp [binaryCurve]

section CharTwo

variable [CharP F 2] [DecidableEq F]

/-- For `x₁ ≠ x₂`, the `x`-coordinates of `P₁ + P₂` and `P₁ - P₂` are exactly the two roots of
`S₃(x₁, x₂, ·)`:  `S₃(x₁, x₂, X) = (x₁ - x₂)² (X - x(P₁+P₂)) (X - x(P₁-P₂))`. -/
theorem S3_factor {A B x₁ x₂ y₁ y₂ : F} (h₁ : (E A B).Equation x₁ y₁) (h₂ : (E A B).Equation x₂ y₂)
    (hx : x₁ ≠ x₂) (X : F) :
    S3 B x₁ x₂ X = (x₁ - x₂) ^ 2 *
      ((X - (E A B).addX x₁ x₂ ((E A B).slope x₁ x₂ y₁ y₂)) *
       (X - (E A B).addX x₁ x₂ ((E A B).slope x₁ x₂ y₁ ((E A B).negY x₂ y₂)))) := by
  have hD : x₁ - x₂ ≠ 0 := sub_ne_zero.mpr hx
  have hD2 : (x₁ - x₂) ^ 2 ≠ 0 := pow_ne_zero 2 hD
  have h2z : (2 : F) = 0 := CharTwo.two_eq_zero
  rw [equation_E_iff] at h₁ h₂
  have hp : (x₁ - x₂) ^ 2 * (E A B).addX x₁ x₂ ((E A B).slope x₁ x₂ y₁ y₂) =
      (y₁ - y₂) ^ 2 + (y₁ - y₂) * (x₁ - x₂) - (A + x₁ + x₂) * (x₁ - x₂) ^ 2 := by
    rw [slope_of_X_ne hx]
    simp only [addX, binaryCurve]
    field_simp
    ring
  have hm : (x₁ - x₂) ^ 2 * (E A B).addX x₁ x₂ ((E A B).slope x₁ x₂ y₁ ((E A B).negY x₂ y₂)) =
      (y₁ + y₂ + x₂) ^ 2 + (y₁ + y₂ + x₂) * (x₁ - x₂) - (A + x₁ + x₂) * (x₁ - x₂) ^ 2 := by
    rw [slope_of_X_ne hx, negY_E]
    simp only [addX, binaryCurve]
    field_simp
    ring
  have key : (x₁ - x₂) ^ 2 * S3 B x₁ x₂ X =
      ((x₁ - x₂) ^ 2 * X - ((y₁ - y₂) ^ 2 + (y₁ - y₂) * (x₁ - x₂) - (A + x₁ + x₂) * (x₁ - x₂) ^ 2)) *
      ((x₁ - x₂) ^ 2 * X -
        ((y₁ + y₂ + x₂) ^ 2 + (y₁ + y₂ + x₂) * (x₁ - x₂) - (A + x₁ + x₂) * (x₁ - x₂) ^ 2)) := by
    unfold S3
    linear_combination (exp := 1) (A*x₁^2 + B + x₁^3 + x₁*x₂ + x₁*y₁ + x₂^2 + y₁^2) * h₁ + (A*x₂^2 + B + x₁^2 + x₁*x₂ + x₂^3 + x₂*y₂ + y₂^2) * h₂ + (2*A^2*x₁^3*x₂ - 3*A^2*x₁^2*x₂^2 + 2*A^2*x₁*x₂^3 + A*B*x₁^2 + A*B*x₂^2 - A*X*x₁^4 + 4*A*X*x₁^3*x₂ - 6*A*X*x₁^2*x₂^2 + 4*A*X*x₁*x₂^3 - A*X*x₂^4 + 3*A*x₁^4*x₂ - 2*A*x₁^3*x₂^2 + A*x₁^3*x₂ + A*x₁^3*y₁ - 2*A*x₁^2*x₂^3 - 2*A*x₁^2*x₂*y₁ + A*x₁^2*x₂*y₂ + A*x₁^2*y₁^2 + A*x₁^2*y₂^2 + 3*A*x₁*x₂^4 + A*x₁*x₂^3 + A*x₁*x₂^2*y₁ - 2*A*x₁*x₂^2*y₂ - 2*A*x₁*x₂*y₁^2 - 2*A*x₁*x₂*y₂^2 + A*x₂^3*y₂ + A*x₂^2*y₁^2 + A*x₂^2*y₂^2 + B^2 + B*x₁^3 + B*x₁^2 + B*x₂^3 + B*x₂^2 + 2*X^2*x₁^3*x₂ - 4*X^2*x₁^2*x₂^2 + 2*X^2*x₁*x₂^3 - X*x₁^5 + 4*X*x₁^4*x₂ - 3*X*x₁^3*x₂^2 + X*x₁^3*x₂ + X*x₁^3*y₁ - 3*X*x₁^2*x₂^3 - 2*X*x₁^2*x₂^2 - 2*X*x₁^2*x₂*y₁ + X*x₁^2*x₂*y₂ + X*x₁^2*y₁^2 + X*x₁^2*y₂^2 + 4*X*x₁*x₂^4 + X*x₁*x₂^3 + X*x₁*x₂^2*y₁ - 2*X*x₁*x₂^2*y₂ - 2*X*x₁*x₂*y₁^2 - 2*X*x₁*x₂*y₂^2 - X*x₂^5 + X*x₂^3*y₂ + X*x₂^2*y₁^2 + X*x₂^2*y₂^2 + x₁^5*x₂ + x₁^4*x₂^2 + x₁^4*x₂ + x₁^4*y₁ - 3*x₁^3*x₂^3 - x₁^3*x₂*y₁ + x₁^3*x₂*y₂ + x₁^3*y₁^2 + x₁^3*y₂^2 + x₁^2*x₂^4 - x₁^2*x₂^2*y₁ - x₁^2*x₂^2*y₂ - x₁^2*x₂*y₁^2 - x₁^2*x₂*y₁ - x₁^2*x₂*y₂^2 - x₁^2*y₁^2 + x₁*x₂^5 + x₁*x₂^4 + x₁*x₂^3*y₁ - x₁*x₂^3*y₂ - x₁*x₂^2*y₁^2 - x₁*x₂^2*y₂^2 - x₁*x₂^2*y₂ - x₁*x₂*y₁^2 + x₁*x₂*y₁*y₂ - x₁*x₂*y₂^2 - 2*x₁*y₁^3 + x₁*y₁*y₂^2 + x₂^4*y₂ + x₂^3*y₁^2 + x₂^3*y₂^2 - x₂^2*y₂^2 + x₂*y₁^2*y₂ - 2*x₂*y₂^3 - y₁^4 + y₁^2*y₂^2 - y₂^4) * h2z
  apply mul_left_cancel₀ hD2
  rw [key, ← hp, ← hm]
  ring


theorem S3_double {A B x y : F} (h : (E A B).Equation x y) (hx0 : x ≠ 0) (X : F) :
    S3 B x x X = x ^ 2 * (X - (E A B).addX x x ((E A B).slope x x y y)) := by
  have h2z : (2 : F) = 0 := CharTwo.two_eq_zero
  rw [equation_E_iff] at h
  have hy : y ≠ (E A B).negY x y := by
    rw [negY_E]; intro hc; apply hx0; linear_combination -hc + (x + y) * h2z
  have hden : y - (E A B).negY x y = x := by rw [negY_E]; linear_combination y * h2z
  have hL : (E A B).slope x x y y = (x ^ 2 + y) / x := by
    rw [slope_of_Y_ne rfl hy, hden]
    congr 1
    simp only [binaryCurve]
    linear_combination (x ^ 2 + A * x - y) * h2z
  rw [hL]
  simp only [addX, binaryCurve, S3]
  field_simp
  linear_combination (exp := 1) h + (2*x^2*X^2 + x^2*y + 2*x^3*X + x^4 + B) * h2z

/-- `sgn s P = P` or `-P` according to the Boolean sign `s`. -/
def sgn {A B : F} (s : Bool) (P : (E A B).Point) : (E A B).Point := if s then -P else P

lemma exists_sgn_add_eq_zero_iff {A B : F} (Q P : (E A B).Point) :
    (∃ s : Bool, Q + sgn s P = 0) ↔ (Q = P ∨ Q = -P) := by
  constructor
  · rintro ⟨s, hs⟩
    cases s
    · right; simpa [sgn] using eq_neg_of_add_eq_zero_left hs
    · left; simpa [sgn] using eq_neg_of_add_eq_zero_left hs
  · rintro (h | h)
    · exact ⟨true, by simp [sgn, h]⟩
    · exact ⟨false, by simp [sgn, h]⟩

lemma some_eq_or_neg_iff {A B xq yq x₃ y₃ : F} (hq : (E A B).Nonsingular xq yq)
    (h₃ : (E A B).Nonsingular x₃ y₃) :
    (Point.some _ _ hq = Point.some _ _ h₃ ∨ Point.some _ _ hq = -Point.some _ _ h₃) ↔ x₃ = xq :=
  by rw [eq_comm (a := xq) |>.symm.trans (eq_comm)]; exact (Point.X_eq_iff).symm.trans (by rw [eq_comm])

lemma zero_ne_or_neg {A B x₃ y₃ : F} (h₃ : (E A B).Nonsingular x₃ y₃) :
    ¬((0 : (E A B).Point) = Point.some _ _ h₃ ∨ (0 : (E A B).Point) = -Point.some _ _ h₃) := by
  rintro (h | h)
  · exact Point.some_ne_zero h₃ h.symm
  · rw [Point.neg_some] at h; exact Point.some_ne_zero _ h.symm

lemma B_ne_zero_of_x_zero {A B y : F} (h : (E A B).Nonsingular 0 y) : B ≠ 0 := by
  have h2z : (2 : F) = 0 := CharTwo.two_eq_zero
  have hn := (nonsingular_iff _ _).mp h
  have he := (equation_E_iff A B 0 y).mp h.1
  intro hB0
  have hy0 : y = 0 := by
    have : y ^ 2 = 0 := by linear_combination he + hB0
    exact pow_eq_zero_iff (n := 2) (by norm_num) |>.mp this
  rcases hn.2 with hn | hn
  · apply hn; simp [binaryCurve, hy0]
  · apply hn; simp [binaryCurve, hy0]

lemma S3_double_iff {A B x₁ y₁ x₃ y₃ : F} (h₁ : (E A B).Nonsingular x₁ y₁)
    (h₃ : (E A B).Nonsingular x₃ y₃) :
    S3 B x₁ x₁ x₃ = 0 ↔
      ((Point.some _ _ h₁ + Point.some _ _ h₁ = Point.some _ _ h₃ ∨
        Point.some _ _ h₁ + Point.some _ _ h₁ = -Point.some _ _ h₃) ∨
       ((0 : (E A B).Point) = Point.some _ _ h₃ ∨ (0 : (E A B).Point) = -Point.some _ _ h₃)) := by
  have h2z : (2 : F) = 0 := CharTwo.two_eq_zero
  by_cases hx0 : x₁ = 0
  · subst hx0
    have hyy : y₁ = (E A B).negY 0 y₁ := by rw [negY_E]; linear_combination y₁ * h2z
    rw [Point.add_self_of_Y_eq hyy, or_self]
    constructor
    · intro hS; exact absurd (by simpa [S3] using hS) (B_ne_zero_of_x_zero h₁)
    · intro hc; exact absurd hc (zero_ne_or_neg h₃)
  · have hy : y₁ ≠ (E A B).negY x₁ y₁ := by
      rw [negY_E]; intro hc; apply hx0; linear_combination -hc + (x₁ + y₁) * h2z
    rw [Point.add_self_of_Y_ne hy, some_eq_or_neg_iff, S3_double h₁.1 hx0]
    have hx2 : x₁ ^ 2 ≠ 0 := pow_ne_zero 2 hx0
    constructor
    · intro hS
      left
      exact sub_eq_zero.mp ((mul_eq_zero.mp hS).resolve_left hx2)
    · rintro (hc | hc)
      · rw [hc, sub_self, mul_zero]
      · exact absurd hc (zero_ne_or_neg h₃)

/-- **Theorem 1 (S₃ correctness, binary curves).**  For affine points `P₁, P₂, P₃` on
`Y² + XY = X³ + AX² + B` over a field of characteristic 2,
`S₃(x(P₁), x(P₂), x(P₃)) = 0` iff `P₁ ± P₂ ± P₃ = 0` for some choice of signs.
(The overall sign of `P₁` can be absorbed, so this is the same as `±P₁ ± P₂ ± P₃ = 0`.) -/
theorem S3_iff {A B x₁ y₁ x₂ y₂ x₃ y₃ : F} (h₁ : (E A B).Nonsingular x₁ y₁)
    (h₂ : (E A B).Nonsingular x₂ y₂) (h₃ : (E A B).Nonsingular x₃ y₃) :
    S3 B x₁ x₂ x₃ = 0 ↔ ∃ s₂ s₃ : Bool,
      Point.some _ _ h₁ + sgn s₂ (Point.some _ _ h₂) + sgn s₃ (Point.some _ _ h₃) = 0 := by
  simp only [exists_sgn_add_eq_zero_iff]
  simp only [Bool.exists_bool, sgn, Bool.false_eq_true, ite_false, ite_true]
  by_cases hx : x₁ = x₂
  · subst hx
    rcases (Point.X_eq_iff (h₁ := h₂) (h₂ := h₁)).mp rfl with hP | hP
    · rw [hP, add_neg_cancel, S3_double_iff h₁ h₃]
    · rw [hP, neg_neg, add_neg_cancel, S3_double_iff h₁ h₃, or_comm]
  · rw [Point.add_of_X_ne hx, Point.neg_some h₂, Point.add_of_X_ne hx, some_eq_or_neg_iff,
      some_eq_or_neg_iff, S3_factor h₁.1 h₂.1 hx]
    have hD2 : (x₁ - x₂) ^ 2 ≠ 0 := pow_ne_zero 2 (sub_ne_zero.mpr hx)
    rw [mul_eq_zero, or_iff_right hD2, mul_eq_zero, sub_eq_zero, sub_eq_zero]

/-- **Frobenius equivariance** (generalises discovery-loop conjecture #14): squaring all
arguments and `B` squares `S₃`.  Hence for `B ∈ F₂` the decomposition set of a Frobenius-twisted
factor base `{v²}` is the Frobenius image of the original one, and the decomposition counts agree
for every `n` — the discovery loop found this as an instance (`n = 8`) and it is proved here
in general. -/
theorem S3_frobenius (B x₁ x₂ x₃ : F) :
    S3 (B ^ 2) (x₁ ^ 2) (x₂ ^ 2) (x₃ ^ 2) = S3 B x₁ x₂ x₃ ^ 2 := by
  have h2 : (2 : F) = 0 := CharTwo.two_eq_zero
  unfold S3
  linear_combination (-(B*x₁^2*x₂^2 + 2*B*x₁^2*x₂*x₃ + B*x₁^2*x₃^2 + 2*B*x₁*x₂^2*x₃ + 2*B*x₁*x₂*x₃^2 + B*x₁*x₂*x₃ + B*x₂^2*x₃^2 + 2*x₁^4*x₂^3*x₃ + 2*x₁^4*x₂^2*x₃^2 + 2*x₁^4*x₂*x₃^3 + 2*x₁^3*x₂^4*x₃ + 6*x₁^3*x₂^3*x₃^2 + x₁^3*x₂^3*x₃ + 6*x₁^3*x₂^2*x₃^3 + 2*x₁^3*x₂^2*x₃^2 + 2*x₁^3*x₂*x₃^4 + x₁^3*x₂*x₃^3 + 2*x₁^2*x₂^4*x₃^2 + 6*x₁^2*x₂^3*x₃^3 + 2*x₁^2*x₂^3*x₃^2 + 2*x₁^2*x₂^2*x₃^4 + 2*x₁^2*x₂^2*x₃^3 + 2*x₁*x₂^4*x₃^3 + 2*x₁*x₂^3*x₃^4 + x₁*x₂^3*x₃^3)) * h2

/-- Zeros of `S₃` are carried to zeros by the Frobenius map, and back. -/
theorem S3_frobenius_iff (B x₁ x₂ x₃ : F) :
    S3 (B ^ 2) (x₁ ^ 2) (x₂ ^ 2) (x₃ ^ 2) = 0 ↔ S3 B x₁ x₂ x₃ = 0 := by
  rw [S3_frobenius]
  exact pow_eq_zero_iff two_ne_zero

end CharTwo

end Semaev
