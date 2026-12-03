import Semaev.S3
import Semaev.Descent
import Mathlib.FieldTheory.IsAlgClosed.AlgebraicClosure
import Mathlib.Algebra.Field.ZMod
import Mathlib.Tactic.ComputeDegree

/-!
# Support for machine-generated relation certificates

`scripts/export_lean_cert.py` turns a Python relation (`data/algebra/note7-result.json`) into
`Semaev/Certificates.lean`.  The certificate has two independent layers:

1. **Computation (`decide`).**  `GF4096` below is a computable model of `F₂[α]/(α¹² + α³ + 1)` on
   natural-number bit masks — the same encoding as `GF2Extension` in
   `src/dlog_algebra/fields.py`.  The kernel evaluates `S₃` and the curve equation on the exported
   integers.
2. **Proof (`linear_combination`).**  For *every* field `K` of characteristic 2 and every
   `α : K` with `α¹² + α³ + 1 = 0`, the embedding `ι α a = Σ bitᵢ(a) αⁱ` sends the exported
   integers to field elements satisfying the same identities; the polynomial cofactors are
   computed by the exporter and checked by `ring`.  These identities are then fed into
   Theorem 1 (`S3_iff`) and Theorem 2 (`solves_iff`).
-/

set_option linter.unusedSectionVars false

namespace Semaev.Cert

/-! ## Layer 1: computable `GF(2¹²)` on bit masks -/

/-- Carry-less multiplication of bit masks (the polynomial product over `F₂`). -/
def clmul (a b : ℕ) : ℕ :=
  (List.range 12).foldl (fun acc i => if b.testBit i then acc ^^^ (a <<< i) else acc) 0

/-- Reduction modulo `α¹² + α³ + 1` (mask `4105`), clearing bits `22 … 12`. -/
def reduce (v : ℕ) : ℕ :=
  ((List.range 11).reverse.foldl
    (fun acc i => if acc.testBit (12 + i) then acc ^^^ (4105 <<< i) else acc) v) % 4096

/-- Multiplication in `F₂[α]/(α¹² + α³ + 1)`. -/
def gmul (a b : ℕ) : ℕ := reduce (clmul a b)

/-- `S₃` on bit masks (`+` is `xor`). -/
def s3 (B x₁ x₂ x₃ : ℕ) : ℕ :=
  let p := gmul x₁ x₂ ^^^ gmul x₁ x₃ ^^^ gmul x₂ x₃
  gmul p p ^^^ gmul (gmul x₁ x₂) x₃ ^^^ B

/-- The curve equation `y² + xy = x³ + Ax² + B` on bit masks. -/
def onCurve (A B x y : ℕ) : Bool :=
  (gmul y y ^^^ gmul x y) == (gmul (gmul x x) x ^^^ gmul A (gmul x x) ^^^ B)

/-! ## Layer 2: transport to any characteristic-2 field containing a root of `α¹² + α³ + 1` -/

variable {K : Type*} [Field K]

/-- The field element of a bit mask: `ι α a = Σ_{i < 12} bitᵢ(a) αⁱ`. -/
def ι (α : K) (a : ℕ) : K := ∑ j : Fin 12, if a.testBit j then α ^ (j : ℕ) else 0

variable [CharP K 2]

lemma two_eq_zero' : (2 : K) = 0 := CharTwo.two_eq_zero

/-- A non-zero `x` makes an affine point of the binary curve non-singular. -/
lemma nonsingular_of_equation {A B x y : K} (h : (E A B).Equation x y) (hx : x ≠ 0) :
    (E A B).Nonsingular x y := by
  refine (WeierstrassCurve.Affine.nonsingular_iff _ _).mpr ⟨h, Or.inr ?_⟩
  intro hc
  apply hx
  simp only [binaryCurve] at hc
  linear_combination -hc + (x + y) * (two_eq_zero' (K := K))

lemma bit_smul [Module (ZMod 2) K] (a i : ℕ) (x : K) :
    bit a i • x = if a.testBit i then x else 0 := by
  unfold bit; split_ifs <;> simp

/-- With the polynomial basis `b j = αʲ`, decoding the `u₁` bits of a 24-bit assignment `a` gives
`ι α u` whenever the low 12 bits of `a` are those of `u`. -/
lemma decodeFull_note7 [Module (ZMod 2) K] (α : K) (b : Module.Basis (Fin 12) (ZMod 2) K)
    (hb : ∀ j, b j = α ^ (j : ℕ)) (a u : ℕ)
    (hbits : ∀ j : Fin 12, a.testBit j = u.testBit j) :
    decodeFull b (note7Assignment a).u = ι α u := by
  unfold decodeFull ι note7Assignment
  refine Finset.sum_congr rfl fun j _ => ?_
  simp only [bit_smul, hb, hbits]

/-- Decoding a 4-bit factor-base coordinate block at offset `off` gives `ι α x` whenever the bits
agree (and `x < 16`). -/
lemma decodeV_note7 [Module (ZMod 2) K] (α : K) (b : Module.Basis (Fin 12) (ZMod 2) K)
    (hb : ∀ j, b j = α ^ (j : ℕ)) (a off x : ℕ) (y : Fin 4 → ZMod 2)
    (hy : ∀ i : Fin 4, y i = bit a (off + i))
    (hbits : ∀ j : Fin 12, ((j : ℕ) < 4 && a.testBit (off + j)) = x.testBit j) :
    decodeV b y = ι α x := by
  unfold decodeV decodeFull ι
  refine Finset.sum_congr rfl fun j _ => ?_
  have hj := hbits j
  simp only [extend, hb]
  split_ifs with h1 h2 h2
  · rw [hy, bit_smul]
    simp only [h1, decide_true, Bool.true_and] at hj
    simp [hj, h2]
  · rw [hy, bit_smul]
    simp only [h1, decide_true, Bool.true_and] at hj
    simp [hj, h2]
  · simp only [h1, decide_false, Bool.false_and] at hj
    exact absurd hj.symm (by simp [h2])
  · simp

/-- **Non-vacuity.**  Some field of characteristic 2 contains a root of `α¹² + α³ + 1`
(an algebraic closure of `F₂`), so the certificates below are not vacuous. -/
instance : Fact (Nat.Prime 2) := ⟨Nat.prime_two⟩

theorem exists_root : ∃ α : AlgebraicClosure (ZMod 2), α ^ 12 + α ^ 3 + 1 = 0 := by
  obtain ⟨α, hα⟩ := IsAlgClosed.exists_root
    (Polynomial.X ^ 12 + Polynomial.X ^ 3 + 1 : Polynomial (AlgebraicClosure (ZMod 2)))
    (by
      have : (Polynomial.X ^ 12 + Polynomial.X ^ 3 + 1 :
          Polynomial (AlgebraicClosure (ZMod 2))).degree = 12 := by compute_degree!
      rw [this]; decide)
  exact ⟨α, by simpa [Polynomial.IsRoot] using hα⟩

end Semaev.Cert
