import Semaev.S3
import Mathlib.LinearAlgebra.Basis.Basic

/-!
# Weil descent for the chained-S₃ system

Reference: arXiv:1504.01175v1, Section 4.5 and 4.5.1: "Let `V` be a set of all polynomials in `α` of
degree `< k`" and "the system consists of `n(t − 1)` coordinate equations in `n(t − 2) + kt`
variables".

We fix an `F₂`-basis `b` of `F` (for `GF(2ⁿ)` the polynomial basis `1, α, …, αⁿ⁻¹`), so an element
of `F` is an `n`-bit vector of coordinates.  The factor base `V` is the set of elements whose
coordinates `≥ k` vanish.  A Boolean assignment fixes the `n` bits of the intermediate
`u₁` and the `k` low bits of each `xᵢ`.  The *coordinate equations* are the `n` coordinates of each
of the two chained `S₃` equations, exactly as in `make_note7_system`
(`src/dlog_algebra/boolean.py`):

  `S₃(u₁, x₁, x₂) = 0`,  `S₃(u₁, x₃, z) = 0`   (`z` = x-coordinate of the target point `R`).

Main results:
* `solves_iff` : an assignment satisfies all `2n` coordinate equations iff the decoded field
  elements satisfy both `S₃` equations;
* `weil_descent` : the decoded tuples of solutions are exactly the tuples `(u₁, x₁, x₂, x₃)` with
  `xᵢ ∈ V` satisfying both equations, and each comes from exactly one assignment;
* `note7_descent` : the same statement at `n = 12, k = 4, t = 3` with the 24-bit variable layout
  used by the Python generator;
* `chain_solves_iff` : the descent statement for the general `t`-point chain.
-/

set_option linter.unusedSectionVars false

noncomputable section

namespace Semaev

open WeierstrassCurve

variable {F : Type*} [Field F] [Module (ZMod 2) F] {n : ℕ} (b : Module.Basis (Fin n) (ZMod 2) F)

/-- Zero-extend a `k`-bit vector to an `n`-bit vector (the coordinates of an element of `V`). -/
def extend {k : ℕ} (x : Fin k → ZMod 2) : Fin n → ZMod 2 :=
  fun j => if h : (j : ℕ) < k then x ⟨j, h⟩ else 0

/-- The field element with coordinates `u` in the basis `b`. -/
def decodeFull (u : Fin n → ZMod 2) : F := ∑ j, u j • b j

/-- The factor-base element with low coordinates `x` and zero higher coordinates. -/
def decodeV {k : ℕ} (x : Fin k → ZMod 2) : F := decodeFull b (extend x)

/-- The factor base: elements whose coordinates of index `≥ k` vanish
("polynomials in `α` of degree `< k`" when `b` is the polynomial basis). -/
def V (k : ℕ) : Set F := {v | ∀ j : Fin n, k ≤ (j : ℕ) → b.repr v j = 0}

lemma repr_decodeFull_apply (u : Fin n → ZMod 2) (j : Fin n) : b.repr (decodeFull b u) j = u j := by
  simp [decodeFull, map_sum, Finsupp.single_apply]

lemma decodeFull_repr (v : F) : decodeFull b (fun j => b.repr v j) = v := by
  unfold decodeFull
  exact b.sum_repr v

lemma decodeFull_injective : Function.Injective (decodeFull b) := by
  intro u u' h
  funext j
  rw [← repr_decodeFull_apply b u j, ← repr_decodeFull_apply b u' j, h]

lemma decodeV_mem {k : ℕ} (x : Fin k → ZMod 2) : decodeV b x ∈ V b k := by
  intro j hj
  unfold decodeV
  rw [repr_decodeFull_apply]
  simp [extend, Nat.not_lt.mpr hj]

lemma decodeV_injective {k : ℕ} (hk : k ≤ n) : Function.Injective (decodeV (n := n) b (k := k)) := by
  intro x x' h
  funext i
  have h' := congrArg (fun v => b.repr v ⟨i, lt_of_lt_of_le i.2 hk⟩) h
  simpa [decodeV, repr_decodeFull_apply, extend] using h'

lemma exists_decodeV {k : ℕ} (hk : k ≤ n) {v : F} (hv : v ∈ V b k) :
    decodeV b (fun i : Fin k => b.repr v ⟨i, lt_of_lt_of_le i.2 hk⟩) = v := by
  conv_rhs => rw [← decodeFull_repr b v]
  unfold decodeV
  congr 1
  funext j
  simp only [extend]
  split_ifs with h
  · rfl
  · exact (hv j (Nat.not_lt.mp h)).symm

/-- A Boolean assignment of the chained `t = 3` system: `n` bits for the intermediate `u₁` and
`k` bits for each of the factor-base coordinates `x₁, x₂, x₃`. -/
structure Assignment (n k : ℕ) where
  u : Fin n → ZMod 2
  x₁ : Fin k → ZMod 2
  x₂ : Fin k → ZMod 2
  x₃ : Fin k → ZMod 2

variable {k : ℕ}

/-- The decoded field elements `(u₁, x₁, x₂, x₃)` of an assignment. -/
def decode (a : Assignment n k) : F × F × F × F :=
  (decodeFull b a.u, decodeV b a.x₁, decodeV b a.x₂, decodeV b a.x₃)

/-- The `j`-th coordinate equation of `S₃(u₁, x₁, x₂)`. -/
def coord₁ (B : F) (a : Assignment n k) (j : Fin n) : ZMod 2 :=
  b.repr (S3 B (decodeFull b a.u) (decodeV b a.x₁) (decodeV b a.x₂)) j

/-- The `j`-th coordinate equation of `S₃(u₁, x₃, z)`. -/
def coord₂ (B z : F) (a : Assignment n k) (j : Fin n) : ZMod 2 :=
  b.repr (S3 B (decodeFull b a.u) (decodeV b a.x₃) z) j

/-- The assignment satisfies all `2n` coordinate equations of the chained system. -/
def Solves (B z : F) (a : Assignment n k) : Prop :=
  ∀ j, coord₁ b B a j = 0 ∧ coord₂ b B z a j = 0

lemma coords_zero_iff (v : F) : (∀ j, b.repr v j = 0) ↔ v = 0 := by
  constructor
  · intro h
    have : b.repr v = 0 := by ext j; exact h j
    simpa using this
  · rintro rfl j; simp

/-- **Descent, per assignment.** The `2n` coordinate equations hold iff both chained `S₃`
equations hold for the decoded field elements. -/
theorem solves_iff (B z : F) (a : Assignment n k) :
    Solves b B z a ↔
      S3 B (decodeFull b a.u) (decodeV b a.x₁) (decodeV b a.x₂) = 0 ∧
      S3 B (decodeFull b a.u) (decodeV b a.x₃) z = 0 := by
  unfold Solves coord₁ coord₂
  rw [forall_and, coords_zero_iff, coords_zero_iff]

/-- **Theorem 2 (Weil descent for the chained `S₃` system, generic in `n` and `k ≤ n`).**
For every tuple `(u₁, x₁, x₂, x₃)` of field elements: the tuple has `x₁, x₂, x₃ ∈ V` and satisfies
`S₃(u₁, x₁, x₂) = 0 ∧ S₃(u₁, x₃, z) = 0` iff it is the decoding of exactly one Boolean assignment
that satisfies all `2n` coordinate equations. -/
theorem weil_descent (hk : k ≤ n) (B z u₁ x₁ x₂ x₃ : F) :
    (x₁ ∈ V b k ∧ x₂ ∈ V b k ∧ x₃ ∈ V b k ∧ S3 B u₁ x₁ x₂ = 0 ∧ S3 B u₁ x₃ z = 0) ↔
      ∃! a : Assignment n k, Solves b B z a ∧ decode b a = (u₁, x₁, x₂, x₃) := by
  constructor
  · rintro ⟨h₁, h₂, h₃, e₁, e₂⟩
    refine ⟨⟨fun j => b.repr u₁ j,
      fun i => b.repr x₁ ⟨i, lt_of_lt_of_le i.2 hk⟩,
      fun i => b.repr x₂ ⟨i, lt_of_lt_of_le i.2 hk⟩,
      fun i => b.repr x₃ ⟨i, lt_of_lt_of_le i.2 hk⟩⟩, ⟨?_, ?_⟩, ?_⟩
    · rw [solves_iff]
      simp only [decodeFull_repr, exists_decodeV b hk h₁, exists_decodeV b hk h₂,
        exists_decodeV b hk h₃]
      exact ⟨e₁, e₂⟩
    · simp only [decode, decodeFull_repr, exists_decodeV b hk h₁, exists_decodeV b hk h₂,
        exists_decodeV b hk h₃]
    · rintro ⟨u, y₁, y₂, y₃⟩ ⟨-, hd⟩
      simp only [decode, Prod.mk.injEq] at hd
      obtain ⟨hu, hy₁, hy₂, hy₃⟩ := hd
      simp only [Assignment.mk.injEq]
      exact ⟨decodeFull_injective b (by rw [hu, decodeFull_repr]),
        decodeV_injective b hk (by rw [hy₁, exists_decodeV b hk h₁]),
        decodeV_injective b hk (by rw [hy₂, exists_decodeV b hk h₂]),
        decodeV_injective b hk (by rw [hy₃, exists_decodeV b hk h₃])⟩
  · rintro ⟨a, ⟨hs, hd⟩, -⟩
    simp only [decode, Prod.mk.injEq] at hd
    obtain ⟨rfl, rfl, rfl, rfl⟩ := hd
    exact ⟨decodeV_mem b _, decodeV_mem b _, decodeV_mem b _, (solves_iff b B z a).mp hs⟩

/-! ### The note-#7 instance: `n = 12, k = 4, t = 3`, 24 Boolean variables -/

/-- Bit `i` of a natural number, as an element of `F₂`. -/
def bit (a i : ℕ) : ZMod 2 := if a.testBit i then 1 else 0

/-- The Python variable layout of `make_note7_system`: bits `0..11` are `u₁`, bits `12..15` are
`x₁`, bits `16..19` are `x₂`, bits `20..23` are `x₃`. -/
def note7Assignment (a : ℕ) : Assignment 12 4 where
  u j := bit a j
  x₁ i := bit a (12 + i)
  x₂ i := bit a (16 + i)
  x₃ i := bit a (20 + i)

/-- **Theorem 2 at the note-#7 parameters.** For `F` with an `F₂`-basis of size `12`, factor base
`V` of dimension `4`: a 24-bit assignment (in the Python layout) solves the 24 coordinate equations
iff its decoding satisfies both chained `S₃` equations; decoded `xᵢ` always lie in `V`. -/
theorem note7_descent (b : Module.Basis (Fin 12) (ZMod 2) F) (B z : F) (a : ℕ) :
    (Solves b B z (note7Assignment a) ↔
      S3 B (decodeFull b (note7Assignment a).u) (decodeV b (note7Assignment a).x₁)
          (decodeV b (note7Assignment a).x₂) = 0 ∧
      S3 B (decodeFull b (note7Assignment a).u) (decodeV b (note7Assignment a).x₃) z = 0) ∧
    decodeV b (note7Assignment a).x₁ ∈ V b 4 ∧ decodeV b (note7Assignment a).x₂ ∈ V b 4 ∧
    decodeV b (note7Assignment a).x₃ ∈ V b 4 :=
  ⟨solves_iff b B z _, decodeV_mem b _, decodeV_mem b _, decodeV_mem b _⟩

/-! ### General `t`: the chain of `t - 1` summation equations -/

/-- The list of `S₃` values of the chain
`S₃(acc, x, u₁), S₃(u₁, x', u₂), …, S₃(u_{t-2}, x_last, z)`.  Malformed shapes give `[1]`,
which is never zero. -/
def chainEqs (B z : F) : F → List F → List F → List F
  | acc, [x], [] => [S3 B acc x z]
  | acc, x :: xs, u :: us => S3 B acc x u :: chainEqs B z u xs us
  | _, _, _ => [1]

/-- The chain holds: every summation equation vanishes. -/
def ChainHolds (B z acc : F) (xs us : List F) : Prop := ∀ e ∈ chainEqs B z acc xs us, e = 0

/-- For `t = 3` the chain is exactly the two equations of the note-#7 system. -/
lemma chainHolds_three (B z u x₁ x₂ x₃ : F) :
    ChainHolds B z x₁ [x₂, x₃] [u] ↔ S3 B x₁ x₂ u = 0 ∧ S3 B u x₃ z = 0 := by
  simp [ChainHolds, chainEqs]

/-- A general-`t` Boolean assignment: bit vectors for the `t` factor-base points (the first
separately) and for the intermediates. -/
def ChainSolves (B z : F) (x₀ : Fin k → ZMod 2) (xs : List (Fin k → ZMod 2))
    (us : List (Fin n → ZMod 2)) : Prop :=
  ∀ e ∈ chainEqs B z (decodeV b x₀) (xs.map (decodeV b)) (us.map (decodeFull b)),
    ∀ j, b.repr e j = 0

/-- **Theorem 2, general `t`.** A Boolean assignment satisfies all coordinate equations of the
`t`-point chain iff the decoded field elements satisfy every chained summation equation. -/
theorem chain_solves_iff (B z : F) (x₀ : Fin k → ZMod 2) (xs : List (Fin k → ZMod 2))
    (us : List (Fin n → ZMod 2)) :
    ChainSolves b B z x₀ xs us ↔
      ChainHolds B z (decodeV b x₀) (xs.map (decodeV b)) (us.map (decodeFull b)) := by
  unfold ChainSolves ChainHolds
  exact forall₂_congr fun e _ => coords_zero_iff b e

end Semaev

end
