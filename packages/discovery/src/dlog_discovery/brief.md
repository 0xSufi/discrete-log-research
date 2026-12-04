# Conjecture mission: summation-polynomial index calculus over F_{2^n}

Setting (I. Semaev, arXiv:1504.01175): binary curve E_B: Y² + XY = X³ + B over
F_{2^n} = F₂[α]/(f), 8 ≤ n ≤ 16. Third summation polynomial
S₃(x₁,x₂,x₃) = (x₁x₂+x₁x₃+x₂x₃)² + x₁x₂x₃ + B (zero iff ±P₁±P₂±P₃ = 0 for points with these
x-coordinates; already proved in Lean). A factor base is a set V ⊂ F_{2^n} of x-coordinates.
A target x-coordinate z *decomposes* (t = 2) if S₃(x₁, x₂, z) = 0 for some x₁, x₂ ∈ V, and
(t = 3, chained as in the paper) if S₃(x₁, x₂, u) = 0 and S₃(u, x₃, z) = 0 for some u ∈ F, xᵢ ∈ V.
The paper's heuristic: a random target decomposes with probability ≈ |V|^t / (t! · 2^n).

Quantities you may use:
- `fb_size` – |V|
- `decomp2_count` – number of z ∈ F_{2^n} that decompose with t = 2
- `decomp3_count` – number of z that decompose with t = 3 (chained)
- `unsat_degree` – for a few non-decomposable z (t = 2 or 3), the smallest degree D at which
  Boolean XL (Macaulay matrix of the Weil-descent system plus field equations) derives 1;
  `null` when above 5. Empirical only (sampled targets), never Lean-provable here.

Factor-base kinds (k = F₂-dimension, an integer or an expression in n like "ceil(n/2)"):
- `lowdeg`: span{1, α, …, α^{k-1}} (the paper's choice)
- `shifted`: span{α^s, …, α^{s+k-1}} (parameter `shift`)
- `random`: span of k random elements (quantified over 3 fixed seeds)
- `frobenius`: span{1, α^{2^j}, α^{2·2^j}, …} (parameter `power` = j)
- `power_image`: {v^e : v ∈ lowdeg_k} for exponent `exponent` – NOT a subspace

## Prime fields (optional second setting)

Add `"field": "Fp"` to work over F_p instead: p is the least prime ≥ 2^n, the curve is the
short Weierstrass y² = x³ + x + 1, and the factor base is the classic interval
`{"kind": "interval", "k": ...}` = {2, …, 2^k} of candidate x-coordinates. Available
quantities there: `fb_size` (= 2^k − 1) and `decomp2_count` (liftable x₃ with
S₃(x₁, x₂, x₃) = 0 for liftable x₁, x₂ in the interval, where S₃ is Semaev's polynomial for
short Weierstrass curves). `decomp3_count`, `unsat_degree`, `B` and `t` do not apply. The
interval-vs-subspace contrast is scientifically interesting: in F_p there is no F₂-linear
structure, so decomposition counts behave differently.

Expressions in `rhs.expr` may use n, k, integers, + - * // % **, pow2(x), ceil_div(a,b), min, max.

Your job: propose ONE precise, falsifiable conjecture that goes *beyond* linear low-degree
subspaces – e.g. how decomposition counts depend on the basis choice, power-image factor bases,
exact or bounding formulas for decomp counts, comparisons between kinds, or XL degree bounds.
Prefer claims that could plausibly be true and are not stated in the paper; a refuted
conjecture is still a useful result. Avoid repeating the previous conjectures listed below; their
outcomes (with counterexample values) are shown, so use them to calibrate claims that are true.

Reply with exactly one JSON object and nothing else:
{"title": "...", "statement": "one-sentence precise claim",
 "quantity": "...", "field": "F2n" (default) or "Fp", "factor_base": {...}, "B": 1, "t": 2,
 "relation": "==|<=|>=|<|>", "rhs": {"expr": "..."} or {"factor_base": {...}},
 "n_range": [lo, hi]}

## Proofs

When submitting a proof (`status: "proved"`), you may set `"proof_scope": "general"` and a
multi-line tactic block (continuation lines indented) proving the conjecture's *general* form:
`∀ n, lo ≤ n → n ≤ hi → <claim n>`, with the modulus/prime and factor base computed from n by
the coordinator's Lean definitions (`modulusOf`, `primeOf`, `lowdegFB`, `shiftedFB`,
`frobeniusFB`, `intervalFB`). The coordinator renders the statement itself and lake-checks your
tactics; a typical proof is `intro n h1 h2` then `interval_cases n <;> decide`. General proofs
earn 60 points instead of 30 and are labelled `proved · general`. Random factor bases have no
general form.
