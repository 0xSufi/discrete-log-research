import Mathlib.Data.ZMod.Basic
import Mathlib.Algebra.Field.ZMod
import Mathlib.Algebra.Module.BigOperators
import Mathlib.Algebra.BigOperators.Group.Finset.Basic
import Mathlib.LinearAlgebra.FiniteDimensional.Lemmas
import Mathlib.LinearAlgebra.Matrix.ToLin
import Mathlib.Data.Matrix.Mul

/-!
# Soundness of the index-calculus linear-algebra stage

Reference: arXiv:1504.01175v1, Section 2 and eq. (6): relations
`aᵢ P + bᵢ Q = Σⱼ cᵢⱼ Fⱼ` over a factor base `F₁, …, F_r` are collected, and a vector in the left
kernel of the relation matrix `(cᵢⱼ)` modulo the group order `ℓ` gives the logarithm.

We work in an arbitrary additive commutative group `G` (e.g. Mathlib's `W.Point`) whose relevant
elements are killed by `ℓ`.  Nothing here is probabilistic: we prove *conditional correctness*.

* `kernel_exists` : with more relations than factor-base elements (`r < m`) a non-zero left kernel
  vector exists modulo a prime `ℓ` (the "full rank / enough relations" step);
* `index_calculus_sound` : if a left-kernel vector `λ` has `Σ λᵢ bᵢ ≢ 0 (mod ℓ)`, then
  `x = -(Σ λᵢ aᵢ) / (Σ λᵢ bᵢ) mod ℓ` satisfies `x • P = Q`.
-/

namespace Semaev

open Finset

variable {G : Type*} [AddCommGroup G]

/-- One collected relation `a P + b Q = Σⱼ cⱼ Fⱼ` (integer coefficients). -/
structure Relation (r : ℕ) where
  a : ℤ
  b : ℤ
  c : Fin r → ℤ

/-- The relation holds in `G` for the points `P, Q` and factor base `FB`. -/
def Relation.Holds {r : ℕ} (rel : Relation r) (P Q : G) (FB : Fin r → G) : Prop :=
  rel.a • P + rel.b • Q = ∑ j, rel.c j • FB j

/-- If `ℓ • g = 0`, integer multiples of `g` only depend on the multiplier modulo `ℓ`. -/
lemma zsmul_eq_of_cast_eq {ℓ : ℕ} {g : G} (hg : (ℓ : ℤ) • g = 0) {m n : ℤ}
    (h : (m : ZMod ℓ) = n) : m • g = n • g := by
  obtain ⟨t, ht⟩ := (ZMod.intCast_eq_intCast_iff_dvd_sub m n ℓ).mp h
  have : n = m + ℓ * t := by linarith
  rw [this, add_zsmul, mul_comm, mul_zsmul, hg, zsmul_zero, add_zero]

lemma zsmul_eq_zero_of_cast {ℓ : ℕ} {g : G} (hg : (ℓ : ℤ) • g = 0) {m : ℤ}
    (h : (m : ZMod ℓ) = 0) : m • g = 0 := by
  rw [zsmul_eq_of_cast_eq hg (n := 0) (by simpa using h), zero_zsmul]

/-- **Enough relations give a kernel vector.**  With `m > r` relations over `r` factor-base
elements, the relation matrix has a non-zero left-kernel vector modulo a prime `ℓ`. -/
theorem kernel_exists {ℓ m r : ℕ} [Fact ℓ.Prime] (C : Matrix (Fin m) (Fin r) (ZMod ℓ))
    (h : r < m) : ∃ v : Fin m → ZMod ℓ, v ≠ 0 ∧ Matrix.vecMul v C = 0 := by
  have hlt : Module.finrank (ZMod ℓ) (Fin r → ZMod ℓ) < Module.finrank (ZMod ℓ) (Fin m → ZMod ℓ) := by
    simpa using h
  have hker : LinearMap.ker (Matrix.vecMulLinear C) ≠ ⊥ :=
    LinearMap.ker_ne_bot_of_finrank_lt (K := ZMod ℓ) (V := Fin m → ZMod ℓ) (V₂ := Fin r → ZMod ℓ) hlt
  obtain ⟨v, hv, hv0⟩ := Submodule.exists_mem_ne_zero_of_ne_bot hker
  exact ⟨v, hv0, by simpa using hv⟩

/-- **Theorem 3 (index-calculus soundness).**  Suppose all collected relations hold, every element
involved is killed by `ℓ`, the vector `λ` (from linear algebra) lies in the left kernel of the
relation matrix modulo `ℓ`, and `B := Σᵢ λᵢ bᵢ` is invertible modulo the prime `ℓ`.  Then the
returned logarithm `x := -(Σᵢ λᵢ aᵢ) · B⁻¹ (mod ℓ)` satisfies `x • P = Q`. -/
theorem index_calculus_sound {ℓ m r : ℕ} [Fact ℓ.Prime] (P Q : G) (FB : Fin r → G)
    (rels : Fin m → Relation r) (hrel : ∀ i, (rels i).Holds P Q FB)
    (hP : (ℓ : ℤ) • P = 0) (hQ : (ℓ : ℤ) • Q = 0) (hF : ∀ j, (ℓ : ℤ) • FB j = 0)
    (lam : Fin m → ℤ) (hker : ∀ j, ((∑ i, lam i * (rels i).c j : ℤ) : ZMod ℓ) = 0)
    (hB : ((∑ i, lam i * (rels i).b : ℤ) : ZMod ℓ) ≠ 0) :
    let x : ℤ := ((-((∑ i, lam i * (rels i).a : ℤ) : ZMod ℓ) /
      ((∑ i, lam i * (rels i).b : ℤ) : ZMod ℓ)).val : ℤ)
    x • P = Q := by
  intro x
  set A : ℤ := ∑ i, lam i * (rels i).a with hA
  set Bs : ℤ := ∑ i, lam i * (rels i).b with hBs
  -- Combine the relations: A • P + Bs • Q = Σⱼ (Σᵢ λᵢ cᵢⱼ) • Fⱼ = 0.
  have hcomb : A • P + Bs • Q = 0 := by
    have e1 : A • P + Bs • Q = ∑ i, lam i • ((rels i).a • P + (rels i).b • Q) := by
      rw [hA, hBs, Finset.sum_smul, Finset.sum_smul, ← Finset.sum_add_distrib]
      refine Finset.sum_congr rfl fun i _ => ?_
      rw [smul_add, mul_smul, mul_smul]
    have e2 : ∑ i, lam i • ((rels i).a • P + (rels i).b • Q) =
        ∑ j, (∑ i, lam i * (rels i).c j) • FB j := by
      have hr : ∀ i, (rels i).a • P + (rels i).b • Q = ∑ j, (rels i).c j • FB j := hrel
      simp_rw [hr, Finset.smul_sum, smul_smul]
      rw [Finset.sum_comm]
      simp_rw [Finset.sum_smul]
    rw [e1, e2]
    exact Finset.sum_eq_zero fun j _ => zsmul_eq_zero_of_cast (hF j) (hker j)
  have hx : (x : ZMod ℓ) = -(A : ZMod ℓ) / (Bs : ZMod ℓ) := by
    simp only [x, Int.cast_natCast, ZMod.natCast_zmod_val, hA, hBs]
  have hxB : ((x * Bs : ℤ) : ZMod ℓ) = ((-A : ℤ) : ZMod ℓ) := by
    push_cast
    rw [hx, div_mul_cancel₀ _ hB]
  -- Bs • (x • P - Q) = 0 and ℓ • (x • P - Q) = 0, with Bs invertible mod ℓ.
  set g := x • P - Q with hg
  have hgℓ : (ℓ : ℤ) • g = 0 := by
    rw [hg, smul_sub, smul_comm, hP, smul_zero, hQ, sub_zero]
  have hgB : Bs • g = 0 := by
    have h1 : Bs • (x • P) = (-A) • P := by
      rw [smul_smul, mul_comm]; exact zsmul_eq_of_cast_eq hP hxB
    have h2 : Bs • Q = -(A • P) := eq_neg_of_add_eq_zero_right hcomb
    rw [hg, smul_sub, h1, h2, neg_smul, sub_self]
  set u : ℤ := (((Bs : ZMod ℓ)⁻¹).val : ℤ)
  have hu : ((u * Bs : ℤ) : ZMod ℓ) = ((1 : ℤ) : ZMod ℓ) := by
    simp only [u]; push_cast
    rw [ZMod.natCast_zmod_val, inv_mul_cancel₀ hB]
  have : g = 0 := by
    calc g = (1 : ℤ) • g := (one_smul _ _).symm
      _ = (u * Bs) • g := (zsmul_eq_of_cast_eq hgℓ hu).symm
      _ = 0 := by rw [mul_smul, hgB, smul_zero]
  exact sub_eq_zero.mp this

end Semaev
