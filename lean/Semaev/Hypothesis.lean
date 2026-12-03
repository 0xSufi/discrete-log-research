import Mathlib.Analysis.SpecialFunctions.Pow.Real
import Mathlib.Analysis.SpecialFunctions.Log.Base
import Mathlib.Analysis.SpecialFunctions.Pow.Asymptotics
import Mathlib.Analysis.SpecialFunctions.Sqrt
import Mathlib.Data.Nat.Factorial.Basic
import Mathlib.Analysis.Complex.ExponentialBounds

/-!
# The sub-exponential complexity claim, as a *conditional* theorem

## The claim being formalised (copied from arXiv:1504.01175v1)

Abstract: "Under a first fall degree assumption the regularity degree of the system is at most 4.
… An heuristic analysis suggests a new asymptotical complexity bound `2^{c √(n ln n)}`,
`c ≈ 1.69` for computing discrete logarithms on an elliptic curve over a field of size `2ⁿ`."

Section 4.5, **Assumption 1**: "Let `q = 2ⁿ` and `2 ≤ m < n`, `k = ⌈n/m⌉`. Also let `V` be a
subspace of dimension `k` in `F_{2ⁿ}`. Then `d_{F4} ≤ 4` for a Boolean equation system equivalent
to (4) for any `2 ≤ t ≤ m`."

Section 4.4, eq. (12): the largest F4 step costs `O(n^{ω d_{F4}})` field operations,
`2.376 ≤ ω ≤ 3`.

Section 4.3, eq. (10): the probability of a decomposition is `P(n, m, m, k) ≈ 2^{mk−n} / m!`.

Section 4.5.2, eq. (14): "the complexity of the first stage is
`2ᵏ n^{4ω} / P(n,m,m,k) ≈ m!/2^{mk−n} · 2ᵏ n^{4ω}` operations … For `ω = 3` that is at most
`m! 2^{n/m} n¹²`."  Eq. (15): "The complexity of the second stage is `2^{kω'}`, where `ω' = 2` is
the sparse linear algebra constant.  One equates (14) and (15) to determine the optimal value
`m ≈ √((2 ln 2) n / ln n)` for large `n`.  The overall complexity is
`2^{kω'} ≈ 2^{nω'/m} = 2^{c √(n ln n)}`, where `c = (2 / ln 2)^{1/2}`."

## What is proved here

The cost model is explicit (`totalCost`, natural numbers of field operations).  Its two heuristic
inputs are **hypotheses**, stated as `Prop`-valued definitions and never as axioms:

* `FirstFallDegreeHyp` — the paper's Assumption 1 (`d_{F4} ≤ 4`);
* `RandomMappingHyp` — the paper's random-mapping success model, eq. (10).

`subexp_conditional` proves, for every `n ≥ 16` and the paper's choice of `m`,
`totalCost ≤ 6 n¹⁹ · 2^{c √(n ln n)}` with `c = √(2 / ln 2)`, and `subexp_asymptotic` derives the
paper's asymptotic form `2^{(c + ε) √(n ln n)}` for every `ε > 0` and all large `n`.  We use the
default F4 cost `[n(m − 1)]^{ω d_{F4}}` with `ω = 3` (the paper's block-structured variant `n^{4ω}`
only changes the polynomial factor).

**Caveat.** Both hypotheses are heuristic.  Assumption 1 is supported by experiments for small
parameters only; first-fall-degree assumptions are known to fail in general and their use for
ECDLP complexity is disputed in the literature.  Nothing in this file proves the hypotheses.
-/

noncomputable section

namespace Semaev.Complexity

open Real Filter

/-- `k = ⌈n / m⌉`, the factor-base dimension. -/
def kOf (n m : ℕ) : ℕ := (n + m - 1) / m

/-- The two heuristic quantities of the method, as functions of `(n, m)` (with `t = m`). -/
structure Model where
  /-- The maximal total degree `d_{F4}` reached by F4 on the Boolean system (4). -/
  dF4 : ℕ → ℕ → ℕ
  /-- The expected number of decomposition attempts needed for one relation. -/
  trials : ℕ → ℕ → ℕ

/-- Cost of the largest F4 / Macaulay step of degree `D` on `N` variables: `N^{ωD}`, `ω = 3`
(eq. (12)). -/
def macaulayCost (N D : ℕ) : ℕ := N ^ (3 * D)

/-- Total cost: collect `2ᵏ` relations, each needing `trials` Gröbner solves of the system in
`n(m − 1)` variables, then sparse linear algebra `2^{2k}` (eq. (14) + eq. (15), `ω' = 2`). -/
def totalCost (M : Model) (n m : ℕ) : ℕ :=
  2 ^ kOf n m * M.trials n m * macaulayCost (n * (m - 1)) (M.dF4 n m) + 2 ^ (2 * kOf n m)

/-- **Assumption 1** of arXiv:1504.01175 (Section 4.5): `d_{F4} ≤ 4` whenever `2 ≤ m < n`.
A hypothesis, not an axiom; heuristic and disputed. -/
def FirstFallDegreeHyp (M : Model) : Prop :=
  ∀ n m : ℕ, 2 ≤ m → m < n → M.dF4 n m ≤ 4

/-- The random-mapping model of Section 4.3, eq. (10): the expected number of attempts is at most
`1 / P(n, m, m, k) = m! / 2^{mk − n}`.  A hypothesis, not an axiom. -/
def RandomMappingHyp (M : Model) : Prop :=
  ∀ n m : ℕ, 2 ≤ m → m < n → M.trials n m * 2 ^ (m * kOf n m - n) ≤ m.factorial

/-- The paper's constant `c = (2 / ln 2)^{1/2} ≈ 1.699`. -/
def cSemaev : ℝ := √(2 / log 2)

/-- The real optimum `m* = √((2 ln 2) n / ln n)`. -/
def mStar (n : ℕ) : ℝ := √(2 * log 2 * n / log n)

/-- The paper's choice of `m`: `⌈m*⌉`. -/
def mOpt (n : ℕ) : ℕ := ⌈mStar n⌉₊

/-- `√(n ln n)`. -/
def S (n : ℕ) : ℝ := √(n * log n)

section Bounds

variable {n : ℕ}

lemma log2_pos : 0 < log 2 := log_pos (by norm_num)

lemma log_ge (hn : 16 ≤ n) : 4 * log 2 ≤ log n := by
  have : (4 : ℝ) * log 2 = log 16 := by
    rw [show (16 : ℝ) = 2 ^ 4 by norm_num, log_pow]; norm_num
  rw [this]
  exact log_le_log (by norm_num) (by exact_mod_cast hn)

lemma logn_pos (hn : 16 ≤ n) : 0 < log n := lt_of_lt_of_le (by linarith [log2_pos]) (log_ge hn)

lemma n_pos (hn : 16 ≤ n) : (0 : ℝ) < n := by
  have : (16 : ℝ) ≤ n := by exact_mod_cast hn
  linarith

lemma mStar_sq (hn : 16 ≤ n) : mStar n ^ 2 = 2 * log 2 * n / log n := by
  unfold mStar
  rw [sq_sqrt]
  have := logn_pos hn; have := n_pos hn; have := log2_pos
  positivity

lemma mStar_pos (hn : 16 ≤ n) : 0 < mStar n := by
  unfold mStar
  apply sqrt_pos.mpr
  have := logn_pos hn; have := n_pos hn; have := log2_pos
  positivity

lemma S_nonneg : 0 ≤ S n := sqrt_nonneg _

lemma cHalf : cSemaev / 2 = √(1 / (2 * log 2)) := by
  unfold cSemaev
  have h2 := log2_pos
  rw [show (1 / (2 * log 2)) = (2 / log 2) / 2 ^ 2 by field_simp,
    sqrt_div' (2 / log 2) (by positivity : (0 : ℝ) ≤ 2 ^ 2), sqrt_sq (by norm_num : (0 : ℝ) ≤ 2)]

/-- `n / m* = (c/2) √(n ln n)`. -/
lemma mStar_mul_cHalf_S (hn : 16 ≤ n) : mStar n * (cSemaev / 2 * S n) = n := by
  rw [cHalf]
  unfold mStar S
  have hl := logn_pos hn; have hN := n_pos hn; have h2 := log2_pos
  rw [← sqrt_mul (by positivity), ← sqrt_mul (by positivity)]
  rw [show 2 * log 2 * n / log n * (1 / (2 * log 2) * (n * log n)) = (n : ℝ) ^ 2 by
    field_simp]
  exact sqrt_sq hN.le

/-- `m* · log₂ √n = (c/2) √(n ln n)`. -/
lemma mStar_mul_log (hn : 16 ≤ n) : mStar n * (log n / (2 * log 2)) = cSemaev / 2 * S n := by
  rw [cHalf]
  unfold mStar S
  have hl := logn_pos hn; have hN := n_pos hn; have h2 := log2_pos
  have e : log n / (2 * log 2) = √((log n / (2 * log 2)) ^ 2) := (sqrt_sq (by positivity)).symm
  rw [e, ← sqrt_mul (by positivity), ← sqrt_mul (by positivity)]
  congr 1
  field_simp

lemma one_lt_mStar (hn : 16 ≤ n) : 1 < mStar n := by
  have hm := mStar_pos hn
  have hsq := mStar_sq hn
  have hl := logn_pos hn; have hN := n_pos hn; have h2 := log2_pos
  -- log n < n * (2 log 2) because log n ≤ n - 1 and 2 log 2 > 1
  have hlogn : log n < 2 * log 2 * n := by
    have h1 : log n ≤ n - 1 := log_le_sub_one_of_pos hN
    have h3 : (1 : ℝ) < 2 * log 2 := by
      have := Real.log_two_gt_d9; linarith
    nlinarith
  have : 1 < mStar n ^ 2 := by
    rw [hsq, lt_div_iff₀ hl]; linarith
  nlinarith

lemma mStar_add_one_le (hn : 16 ≤ n) : mStar n + 1 ≤ √n := by
  have hm := mStar_pos hn
  have hsq := mStar_sq hn
  have hl := logn_pos hn; have hN := n_pos hn; have h2 := log2_pos
  have hlg := log_ge hn
  have hsqrtn : (4 : ℝ) ≤ √n := by
    rw [show (4 : ℝ) = √16 by rw [show (16 : ℝ) = 4 ^ 2 by norm_num, sqrt_sq (by norm_num)]]
    exact sqrt_le_sqrt (by exact_mod_cast hn)
  -- m*² ≤ n / 2
  have hhalf : mStar n ^ 2 ≤ n / 2 := by
    rw [hsq, div_le_div_iff₀ hl (by norm_num)]
    nlinarith
  have hs2 : √n ^ 2 = n := sq_sqrt hN.le
  -- (m* + 1)² ≤ n:  m*² + 2 m* + 1 ≤ n/2 + 2 m* + 1 and m* ≤ √n / √2 < 3√n/4
  have hm' : mStar n ≤ 3 / 4 * √n := by
    have : mStar n ^ 2 ≤ (3 / 4 * √n) ^ 2 := by nlinarith
    exact le_of_sq_le_sq this (by positivity)
  nlinarith

lemma two_rpow_logb (hn : 16 ≤ n) : (2 : ℝ) ^ (log n / (2 * log 2)) = √n := by
  have hN := n_pos hn; have h2 := log2_pos
  rw [rpow_def_of_pos (by norm_num), sqrt_eq_rpow, rpow_def_of_pos hN]
  congr 1
  field_simp

lemma mOpt_facts (hn : 16 ≤ n) :
    mStar n ≤ mOpt n ∧ (mOpt n : ℝ) ≤ √n ∧ 2 ≤ mOpt n ∧ mOpt n < n := by
  have hm := mStar_pos hn
  have h1 : mStar n ≤ mOpt n := Nat.le_ceil _
  have h2 : (mOpt n : ℝ) < mStar n + 1 := Nat.ceil_lt_add_one hm.le
  have h3 := mStar_add_one_le hn
  have h4 := one_lt_mStar hn
  have hN := n_pos hn
  have hsq : √n < n := by
    have h16 : (16 : ℝ) ≤ n := by exact_mod_cast hn
    have hs4 : (4 : ℝ) ≤ √n := by
      rw [show (4 : ℝ) = √16 by rw [show (16 : ℝ) = 4 ^ 2 by norm_num, sqrt_sq (by norm_num)]]
      exact sqrt_le_sqrt h16
    have := sq_sqrt hN.le
    nlinarith
  refine ⟨h1, by linarith, ?_, ?_⟩
  · have : (1 : ℝ) < mOpt n := lt_of_lt_of_le h4 h1
    exact_mod_cast this
  · have : (mOpt n : ℝ) < n := by linarith
    exact_mod_cast this

lemma kOf_le (n m : ℕ) (hm : 0 < m) : (kOf n m : ℝ) ≤ n / m + 1 := by
  have h := Nat.div_mul_le_self (n + m - 1) m
  have hmR : (0 : ℝ) < m := by exact_mod_cast hm
  have h' : (kOf n m : ℝ) * m ≤ n + m := by
    have : kOf n m * m ≤ n + m := le_trans h (by omega)
    exact_mod_cast this
  rw [div_add_one hmR.ne', le_div_iff₀ hmR]; exact h'

/-- **Theorem 4 (conditional sub-exponential bound).**  Under Assumption 1
(`FirstFallDegreeHyp`) and the random-mapping model (`RandomMappingHyp`), with the paper's choice
`m = ⌈√((2 ln 2) n / ln n)⌉`, the total cost of the method is at most
`6 n¹⁹ · 2^{c √(n ln n)}`, `c = (2 / ln 2)^{1/2}`, for every `n ≥ 16`. -/
theorem subexp_conditional (M : Model) (hF : FirstFallDegreeHyp M) (hR : RandomMappingHyp M)
    (n : ℕ) (hn : 16 ≤ n) :
    (totalCost M n (mOpt n) : ℝ) ≤ 6 * (n : ℝ) ^ 19 * (2 : ℝ) ^ (cSemaev * S n) := by
  obtain ⟨hms, hmsq, hm2, hmn⟩ := mOpt_facts hn
  set m := mOpt n with hmdef
  set k := kOf n m with hkdef
  have hN := n_pos hn
  have hmpos : (0 : ℝ) < m := by exact_mod_cast (show 0 < m by omega)
  have hmsp := mStar_pos hn
  have hS := (S_nonneg (n := n))
  have h2 := log2_pos
  set a := log n / (2 * log 2) with ha
  have hapos : 0 ≤ a := by have := logn_pos hn; positivity
  -- k ≤ (c/2) S + 1
  have hk : (k : ℝ) ≤ cSemaev / 2 * S n + 1 := by
    have e : (n : ℝ) / mStar n = cSemaev / 2 * S n := by
      rw [div_eq_iff hmsp.ne']; rw [← mStar_mul_cHalf_S hn]; ring
    have : (n : ℝ) / m ≤ n / mStar n := div_le_div_of_nonneg_left hN.le hmsp hms
    linarith [kOf_le n m (by omega)]
  -- the hypotheses
  have htr : M.trials n m ≤ m.factorial := by
    have := hR n m hm2 hmn
    exact le_trans (Nat.le_mul_of_pos_right _ (by positivity)) this
  have hd : M.dF4 n m ≤ 4 := hF n m hm2 hmn
  have hbase : 1 ≤ n * (m - 1) := Nat.one_le_iff_ne_zero.mpr (by
    apply Nat.mul_ne_zero <;> omega)
  have hmac : macaulayCost (n * (m - 1)) (M.dF4 n m) ≤ (n * (m - 1)) ^ 12 := by
    unfold macaulayCost
    exact Nat.pow_le_pow_right hbase (by omega)
  have hT1 : 2 ^ k * M.trials n m * macaulayCost (n * (m - 1)) (M.dF4 n m) ≤
      2 ^ k * m ^ m * (n * (m - 1)) ^ 12 := by
    gcongr
    exact le_trans htr (Nat.factorial_le_pow m)
  -- real bounds for each factor
  have b1 : (2 : ℝ) ^ k ≤ 2 * (2 : ℝ) ^ (cSemaev / 2 * S n) := by
    rw [← rpow_natCast, show (2 : ℝ) * 2 ^ (cSemaev / 2 * S n) = 2 ^ (cSemaev / 2 * S n + 1) by
      rw [rpow_add (by norm_num), rpow_one]; ring]
    exact rpow_le_rpow_of_exponent_le (by norm_num) hk
  have b2 : (m : ℝ) ^ m ≤ (2 : ℝ) ^ (cSemaev / 2 * S n) * √n := by
    calc (m : ℝ) ^ m ≤ (√n) ^ m := pow_le_pow_left₀ hmpos.le hmsq m
      _ = (2 : ℝ) ^ (a * m) := by rw [← two_rpow_logb hn, ← rpow_natCast, ← rpow_mul (by norm_num)]
      _ ≤ (2 : ℝ) ^ (a * (mStar n + 1)) := by
          apply rpow_le_rpow_of_exponent_le (by norm_num)
          apply mul_le_mul_of_nonneg_left _ hapos
          have := Nat.ceil_lt_add_one hmsp.le (R := ℝ)
          rw [hmdef]; unfold mOpt; linarith
      _ = (2 : ℝ) ^ (cSemaev / 2 * S n) * √n := by
          rw [mul_add, mul_one, rpow_add (by norm_num), two_rpow_logb hn, mul_comm a,
            mStar_mul_log hn]
  have b3 : ((n * (m - 1) : ℕ) : ℝ) ^ 12 ≤ (n : ℝ) ^ 18 := by
    have hm1 : ((m - 1 : ℕ) : ℝ) ≤ √n := by
      have : ((m - 1 : ℕ) : ℝ) ≤ m := by exact_mod_cast Nat.sub_le m 1
      linarith
    calc ((n * (m - 1) : ℕ) : ℝ) ^ 12 = ((n : ℝ) * ((m - 1 : ℕ) : ℝ)) ^ 12 := by push_cast; ring
      _ ≤ ((n : ℝ) * √n) ^ 12 := by gcongr
      _ = (n : ℝ) ^ 18 := by
          rw [mul_pow, show (√(n : ℝ)) ^ 12 = (√(n : ℝ) ^ 2) ^ 6 by ring, sq_sqrt hN.le]; ring
  have hsqn : √(n : ℝ) ≤ n := by
    have := sq_sqrt hN.le
    nlinarith [sqrt_nonneg (n : ℝ), (show (1 : ℝ) ≤ n by linarith [show (16:ℝ) ≤ n by exact_mod_cast hn])]
  have hC : (2 : ℝ) ^ (cSemaev * S n) =
      (2 : ℝ) ^ (cSemaev / 2 * S n) * (2 : ℝ) ^ (cSemaev / 2 * S n) := by
    rw [← rpow_add (by norm_num)]; ring_nf
  have hn1 : (1 : ℝ) ≤ (n : ℝ) ^ 19 := one_le_pow₀ (by linarith [show (16:ℝ) ≤ n by exact_mod_cast hn])
  have hpos : (0 : ℝ) < (2 : ℝ) ^ (cSemaev / 2 * S n) := by positivity
  -- term 1
  have t1 : ((2 ^ k * m ^ m * (n * (m - 1)) ^ 12 : ℕ) : ℝ) ≤
      2 * (n : ℝ) ^ 19 * (2 : ℝ) ^ (cSemaev * S n) := by
    push_cast
    calc (2 : ℝ) ^ k * (m : ℝ) ^ m * ((n : ℝ) * ((m - 1 : ℕ) : ℝ)) ^ 12
        ≤ (2 * (2 : ℝ) ^ (cSemaev / 2 * S n)) * ((2 : ℝ) ^ (cSemaev / 2 * S n) * √n) * (n : ℝ) ^ 18 := by
          have b3' := b3; push_cast at b3'
          gcongr
      _ = 2 * (√n * (n : ℝ) ^ 18) * (2 : ℝ) ^ (cSemaev * S n) := by rw [hC]; ring
      _ ≤ 2 * ((n : ℝ) * (n : ℝ) ^ 18) * (2 : ℝ) ^ (cSemaev * S n) := by gcongr
      _ = 2 * (n : ℝ) ^ 19 * (2 : ℝ) ^ (cSemaev * S n) := by ring
  -- term 2
  have t2 : ((2 ^ (2 * k) : ℕ) : ℝ) ≤ 4 * (n : ℝ) ^ 19 * (2 : ℝ) ^ (cSemaev * S n) := by
    push_cast
    calc (2 : ℝ) ^ (2 * k) = ((2 : ℝ) ^ k) ^ 2 := by ring
      _ ≤ (2 * (2 : ℝ) ^ (cSemaev / 2 * S n)) ^ 2 := by gcongr
      _ = 4 * (2 : ℝ) ^ (cSemaev * S n) := by rw [hC]; ring
      _ ≤ 4 * (n : ℝ) ^ 19 * (2 : ℝ) ^ (cSemaev * S n) := by
          have : (0 : ℝ) ≤ (2 : ℝ) ^ (cSemaev * S n) := by positivity
          nlinarith
  have hT1R : ((2 ^ k * M.trials n m * macaulayCost (n * (m - 1)) (M.dF4 n m) : ℕ) : ℝ) ≤
      ((2 ^ k * m ^ m * (n * (m - 1)) ^ 12 : ℕ) : ℝ) := by exact_mod_cast hT1
  unfold totalCost
  push_cast at hT1R t1 t2 ⊢
  linarith

/-- **Theorem 4, asymptotic form (the paper's stated bound).**  Under the same hypotheses, for
every `ε > 0` and all sufficiently large `n`, the cost is at most `2^{(c + ε) √(n ln n)}`,
i.e. `2^{(c + o(1)) √(n ln n)}` with `c = (2 / ln 2)^{1/2} ≈ 1.69`. -/
theorem subexp_asymptotic (M : Model) (hF : FirstFallDegreeHyp M) (hR : RandomMappingHyp M)
    (ε : ℝ) (hε : 0 < ε) :
    ∀ᶠ n : ℕ in atTop, (totalCost M n (mOpt n) : ℝ) ≤ (2 : ℝ) ^ ((cSemaev + ε) * S n) := by
  have h2 := log2_pos
  have hδ : 0 < ε * log 2 / 38 := by positivity
  have h1 : ∀ᶠ x : ℝ in atTop, log x ≤ (ε * log 2 / 38) * x ^ (1 / 2 : ℝ) := by
    have := (isLittleO_log_rpow_atTop (r := 1 / 2) (by norm_num)).bound hδ
    filter_upwards [this, eventually_ge_atTop 1] with x hx hx1
    rw [Real.norm_of_nonneg (log_nonneg hx1), Real.norm_of_nonneg (by positivity)] at hx
    exact hx
  have h2' : ∀ᶠ x : ℝ in atTop, log 6 ≤ (ε * log 2 / 2) * x ^ (1 / 2 : ℝ) :=
    ((tendsto_rpow_atTop (by norm_num : (0 : ℝ) < 1 / 2)).const_mul_atTop
      (by positivity : (0 : ℝ) < ε * log 2 / 2)).eventually_ge_atTop (log 6)
  filter_upwards [tendsto_natCast_atTop_atTop.eventually h1,
    tendsto_natCast_atTop_atTop.eventually h2', eventually_ge_atTop 16] with n hn1 hn2 hn
  have hN := n_pos hn
  have hl := logn_pos hn
  rw [← sqrt_eq_rpow] at hn1 hn2
  -- √n ≤ S n
  have hsS : √(n : ℝ) ≤ S n := by
    unfold S
    apply sqrt_le_sqrt
    have : (1 : ℝ) ≤ log n := by
      have := log_ge hn; have := Real.log_two_gt_d9; linarith
    nlinarith
  have hpoly : 6 * (n : ℝ) ^ 19 ≤ (2 : ℝ) ^ (ε * S n) := by
    rw [rpow_def_of_pos (by norm_num), ← exp_log (by positivity : (0 : ℝ) < 6 * (n : ℝ) ^ 19)]
    apply exp_le_exp.mpr
    rw [log_mul (by norm_num) (by positivity), log_pow]
    push_cast
    have : ε * log 2 * √(n : ℝ) ≤ ε * log 2 * S n := by gcongr
    nlinarith
  calc (totalCost M n (mOpt n) : ℝ) ≤ 6 * (n : ℝ) ^ 19 * (2 : ℝ) ^ (cSemaev * S n) :=
        subexp_conditional M hF hR n hn
    _ ≤ (2 : ℝ) ^ (ε * S n) * (2 : ℝ) ^ (cSemaev * S n) := by gcongr
    _ = (2 : ℝ) ^ ((cSemaev + ε) * S n) := by rw [← rpow_add (by norm_num)]; ring_nf

end Bounds

end Semaev.Complexity
