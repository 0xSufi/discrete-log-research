import Semaev.S3

/-!
# Computable finite-field quantities for the discovery loop

`dlog_discovery` (Python) states conjectures about factor bases and decompositions in small
binary fields `F₂[α]/(f)` with `8 ≤ n ≤ 16`.  Conjectures that survive Python falsification are
restated here — against these *Lean* definitions — and checked by evaluation (`decide` /
`native_decide`).  The Python implementation is independent; a Lean proof of an exported value
therefore also cross-checks the Python code.

Elements are bit masks `< 2ⁿ`; `f` is given by its mask (e.g. `0x11B` for `n = 8`).
-/

namespace Semaev.Finite

/-- Carry-less product of two `n`-bit masks. -/
def clmul (n a b : ℕ) : ℕ :=
  (List.range n).foldl (fun acc i => if b.testBit i then acc ^^^ (a <<< i) else acc) 0

/-- Reduce a mask of degree `< 2n - 1` modulo the degree-`n` polynomial `f`. -/
def reduce (n f v : ℕ) : ℕ :=
  ((List.range (n - 1)).reverse.foldl
    (fun acc i => if acc.testBit (n + i) then acc ^^^ (f <<< i) else acc) v) % 2 ^ n

/-- Multiplication in `F₂[α]/(f)`. -/
def mul (n f a b : ℕ) : ℕ := reduce n f (clmul n a b)

/-- Exponentiation by repeated multiplication (exponents here are tiny). -/
def pow (n f a : ℕ) : ℕ → ℕ
  | 0 => 1
  | e + 1 => mul n f (pow n f a e) a

/-- `S₃(x₁, x₂, x₃) = (x₁x₂ + x₁x₃ + x₂x₃)² + x₁x₂x₃ + B` (arXiv:1504.01175, eq. (13)). -/
def s3 (n f B x₁ x₂ x₃ : ℕ) : ℕ :=
  let p := mul n f x₁ x₂ ^^^ mul n f x₁ x₃ ^^^ mul n f x₂ x₃
  mul n f p p ^^^ mul n f (mul n f x₁ x₂) x₃ ^^^ B

/-- All `F₂`-linear combinations of a list of basis masks (with repetitions if dependent). -/
def span : List ℕ → List ℕ
  | [] => [0]
  | b :: bs => let s := span bs; s ++ s.map (· ^^^ b)

/-- Factor-base families. -/
inductive FB where
  /-- the span of explicit basis masks (low-degree, shifted, random and Frobenius bases) -/
  | span (basis : List ℕ)
  /-- the image `{v^e | deg v < k}` of the low-degree space under `v ↦ vᵉ` (not a subspace) -/
  | powImage (k e : ℕ)

/-- The (deduplicated) element list of a factor base. -/
def FB.elems (n f : ℕ) : FB → List ℕ
  | .span basis => (Semaev.Finite.span basis).eraseDups
  | .powImage k e => ((List.range (2 ^ k)).map (fun v => pow n f v e)).eraseDups

/-- `|V|` (the curve constant `B` is accepted for a uniform signature and ignored). -/
def fbSize (n f _B : ℕ) (V : FB) : ℕ := (V.elems n f).length

/-- `#{z ∈ F | ∃ x₁ x₂ ∈ V, S₃(x₁, x₂, z) = 0}`: x-coordinates decomposable over two factor-base
points (`t = 2`). -/
def decomp2Count (n f B : ℕ) (V : FB) : ℕ :=
  let els := V.elems n f
  ((List.range (2 ^ n)).filter
    (fun z => els.any fun x₁ => els.any fun x₂ => s3 n f B x₁ x₂ z == 0)).length

/-- `#{z | ∃ x₁ x₂ x₃ ∈ V, ∃ u, S₃(x₁, x₂, u) = 0 ∧ S₃(u, x₃, z) = 0}` (`t = 3`, chained). -/
def decomp3Count (n f B : ℕ) (V : FB) : ℕ :=
  let els := V.elems n f
  let us := (List.range (2 ^ n)).filter
    (fun u => els.any fun x₁ => els.any fun x₂ => s3 n f B x₁ x₂ u == 0)
  ((List.range (2 ^ n)).filter
    (fun z => us.any fun u => els.any fun x₃ => s3 n f B u x₃ z == 0)).length

/-! ## Parametric factor bases for general (∀ n) statements

The discovery loop's general-proof mode states a conjecture as `∀ n, lo ≤ n → n ≤ hi → …`
with the field modulus and the factor base computed *from n* by the definitions below, instead
of a conjunction of per-n instances.  The `example`s after each definition pin the parametric
form to the explicit per-n form used by instance statements (checked at build time). -/

/-- The field modulus table (same values as `dlog_discovery.field.MODULI`); 0 outside 8..16. -/
def modulusOf : ℕ → ℕ
  | 8 => 0x11B
  | 9 => 0x211
  | 10 => 0x409
  | 11 => 0x805
  | 12 => 0x1009
  | 13 => 0x201B
  | 14 => 0x4021
  | 15 => 0x8003
  | 16 => 0x1002B
  | _ => 0

/-- `span{1, α, …, α^{k-1}}` (basis masks `2^i`, valid for `k ≤ n`). -/
def lowdegFB (k : ℕ) : FB := .span ((List.range k).map (2 ^ ·))

/-- `span{α^s, …, α^{s+k-1}}` (masks `2^{s+i}`, valid for `s + k ≤ n`). -/
def shiftedFB (s k : ℕ) : FB := .span ((List.range k).map (fun i => 2 ^ (s + i)))

/-- `span{1, α^{2^j}, α^{2·2^j}, …}`: Frobenius-twisted low-degree basis (as in the Python
`frobenius` kind, `pow n f (2^i) (2^j)`). -/
def frobeniusFB (n f k j : ℕ) : FB := .span ((List.range k).map (fun i => pow n f (2 ^ i) (2 ^ j)))

example : lowdegFB 4 = FB.span [1, 2, 4, 8] := rfl
example : shiftedFB 2 3 = FB.span [4, 8, 16] := rfl
example : frobeniusFB 8 0x11B 3 1 = FB.span [1, 4, 16] := rfl
example : modulusOf 8 = 0x11B ∧ modulusOf 16 = 0x1002B ∧ modulusOf 7 = 0 := ⟨rfl, rfl, rfl⟩

end Semaev.Finite
