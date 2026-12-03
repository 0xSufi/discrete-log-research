# `lean/` — formal foundation for summation-polynomial index calculus

Lean 4 + Mathlib formalisation of the parts of I. Semaev, *New algorithm for the discrete
logarithm problem on elliptic curves*, [arXiv:1504.01175v1](https://arxiv.org/abs/1504.01175v1) (2015) that the
rest of this repository relies on. Everything here is checked by `lake build`. There are no
placeholder proofs and no project-specific axioms. Heuristic assumptions are `Prop`-valued
**hypotheses** that appear as explicit premises of the theorems that use them.

```bash
cd lean
lake exe cache get              # download prebuilt Mathlib .oleans (several GB; once)
lake build                      # builds Semaev.*
lake env lean AxiomCheck.lean   # prints the axioms of every main theorem
../scripts/lean_tamper_test.sh  # a forged certificate (x2 = 12) must fail to build
```

## Build setup

- **Toolchain.** `lean-toolchain` pins Lean `v4.35.0-rc3`; [elan](https://github.com/leanprover/elan) installs it automatically.
- **Mathlib.** `lakefile.lean` pins Mathlib commit `696364883ced7a851c9365688be38f405f352f90` (after tag `v4.35.0-rc3`); `lake-manifest.json` pins its dependencies.
- **No vendored sources.** No Mathlib sources are copied under `lean/`.
- **Coordinator.** The coordinator finds this project automatically from a source checkout, or through `DLOG_LEAN_DIR`. Without a built project it still falsifies conjectures but cannot prove them.

## What is proved

| # | Statement (Lean name) | File | Paper |
|---|---|---|---|
| 1 | `Semaev.S3_iff` — for nonsingular points `P₁,P₂,P₃` on `E: Y² + XY = X³ + AX² + B` over any field of characteristic 2, `S₃(x₁,x₂,x₃) = 0 ↔ ∃ signs, P₁ ± P₂ ± P₃ = 0` | `Semaev/S3.lean` | §2, eq. (13) |
| 1 | `Semaev.S3_symmetric` — `S₃` is invariant under all permutations of its arguments | `Semaev/S3.lean` | §2 |
| 1′ | `Semaev.S3_frobenius`, `Semaev.S3_frobenius_iff` — `S₃(B², x₁², x₂², x₃²) = S₃(B, x₁, x₂, x₃)²` in characteristic 2. This generalises discovery-loop conjecture #14, which was found by the model and lake-proved for `n = 8`. For `B ∈ F₂` it follows that a Frobenius-twisted factor base `{v²}` has exactly the same number of decomposable targets as `V`, for every `n` | `Semaev/S3.lean` | **not in the paper** |
| 2 | `Semaev.weil_descent` — for a basis `b` of `F` over `F₂` and `V = {coordinates ≥ k vanish}`, there is a **unique** Boolean assignment of `(u₁, x₁, x₂, x₃)` that solves the Weil-descent system iff `u₁ ∈ F`, `xᵢ ∈ V`, and both chained `S₃` equations hold | `Semaev/Descent.lean` | §3, eq. (4)/(6) |
| 2 | `Semaev.note7_descent` — the `n = 12, k = 4, t = 3` instance with exactly the bit layout of `dlog_algebra` (bits 0–11 `u₁`, 12–15 `x₁`, 16–19 `x₂`, 20–23 `x₃`) | `Semaev/Descent.lean` | §3 |
| 2 | `Semaev.chain_solves_iff` — the generic chain of length `t` (any `n, k, t`) | `Semaev/Descent.lean` | eq. (4) |
| 3 | `Semaev.index_calculus_sound` — if every relation `aᵢP + bᵢQ = Σ cᵢⱼ Fⱼ` holds in a group of prime order `ℓ` and a left-kernel vector `λ` of the relation matrix has `Σ λᵢbᵢ ≠ 0 (mod ℓ)`, then `x := −(Σλᵢaᵢ)/(Σλᵢbᵢ)` satisfies `x • P = Q` | `Semaev/IndexCalculus.lean` | §1 |
| 3 | `Semaev.kernel_exists` — more relations than factor-base elements give a nonzero kernel vector over `ZMod ℓ` | `Semaev/IndexCalculus.lean` | §1 |
| 4 | `Semaev.Complexity.subexp_conditional` — **under the hypotheses below**, total cost `≤ 6 n¹⁹ · 2^{c√(n ln n)}` for all `n ≥ 16`, `c = √(2/ln 2)` | `Semaev/Hypothesis.lean` | §4.3–4.5, eqs. (10), (12), (14), (15) |
| 4 | `Semaev.Complexity.subexp_asymptotic` — **under the hypotheses**, for every `ε > 0` the cost is eventually `≤ 2^{(c+ε)√(n ln n)}` (the paper's `c ≈ 1.69` bound) | `Semaev/Hypothesis.lean` | abstract, §4.5.2 |
| 5 | `Semaev.Cert.Note7.relation_first`, `relation_second`, `assignment_solves` — the note-7 solution exported from `lean/certificates/note7-result.json` gives two curve relations `±P₁ ± P₂ ± U = 0`, `±U ± P₃ ± R = 0` and solves the descent system, in **every** field `F₂[α]/(α¹²+α³+1)`. `Semaev.Cert.exists_root` shows such a field exists, so the statement is not vacuous | `Semaev/Certificates.lean` (generated), `Semaev/CertBase.lean` | — |

## What is hypothesised (not proved)

`Semaev/Hypothesis.lean` copies the paper's complexity claim verbatim, with section and equation
numbers. Its docstring quotes the abstract, Assumption 1 (§4.5), eq. (10), eq. (12), and
eqs. (14)/(15). The proved result is conditional on two `def … : Prop` hypotheses about a cost
`Model`:

- **`FirstFallDegreeHyp`**: the paper's Assumption 1, `d_F4 ≤ 4` for `2 ≤ m < n`.
- **`RandomMappingHyp`**: the random-mapping decomposition model, eq. (10), `P ≈ 2^{mk−n}/m!`.
  It is used as `trials · 2^{mk−n} ≤ m!`.

Both are **heuristic and disputed**:
- Assumption 1 rests on small-parameter experiments.
- First-fall-degree assumptions fail for general systems, and their use for ECDLP complexity has been challenged in the literature.
- Nothing in this directory proves either one.

The cost model is explicit and uses natural numbers:
- `macaulayCost N D = N^{3D}`: dense degree-`D` Macaulay/XL elimination with `ω = 3`.
- `totalCost = 2ᵏ · trials · macaulayCost(n(m−1), d_F4) + 2^{2k}`: the relation stage plus sparse linear algebra with `ω' = 2`.

## Axioms (`lake env lean AxiomCheck.lean`)

- **Theorems 1–4** depend only on `propext`, `Classical.choice`, `Quot.sound`. `S3_symmetric` uses only `propext` and `Quot.sound`.
- **The certificate** uses `decide +kernel`, a kernel evaluation, so it adds no `Lean.ofReduceBool`. Its `computed` lemma depends on `[propext]` only.

## Certificate pipeline and tamper test

1. `scripts/export_lean_cert.py lean/certificates/note7-result.json lean/Semaev/Certificates.lean` writes the decoded field elements, curve points and integer-polynomial cofactor certificates.
2. Each field identity `e = 0` in `F₂[α]/(f)` is proved as `e = q·f + 2·r` with `linear_combination`, where `q` and `r` are computed by the exporter. Nonzero denominators carry explicit inverses.
3. The exporter does **not** validate its input. A wrong value surfaces only as a Lean build error.
4. `scripts/lean_tamper_test.sh` sets `x2 = 12` in a copy of the JSON, regenerates, and checks that `lake build` fails. It then restores the genuine file and checks that the build succeeds.

## `Semaev/Finite.lean` — evaluation model for the discovery loop

This file holds computable definitions over `ℕ` bit masks:
- `mul` and `s3` in `F₂[α]/(f)`;
- factor-base families `FB.span` and `FB.powImage`;
- the counts `fbSize`, `decomp2Count` and `decomp3Count`.

The `dlog_discovery` package restates surviving conjectures against these definitions and proves
them by evaluation:
- **Kernel evaluation first:** `decide +kernel`, which has no extra axioms.
- **Compiled evaluation as fallback:** `native_decide`. In this Lean version it records a per-theorem auxiliary axiom `<thm>._native.native_decide.ax_…`, which means trusting the Lean compiler, as `Lean.ofReduceBool` does.

The coordinator lake-checks every claimed proof itself and stores which axioms it used. Generated
proof files live in the coordinator database and are served by `/api/conjectures/{id}`. They are
not copied into this directory.

The Python implementation (`packages/discovery/src/dlog_discovery/quantities.py`) is independent of this file. The
two agree on reference values, for example `decomp2Count 8 0x11B 1 (.span [1,2,4]) = 30` and
`decomp3Count … = 76`.

## Not formalised

- The Gröbner/XL machinery itself, and any `d_F4` measurement: these are the hypothesis.
- Correctness of the Python solvers.
- Rho/BSGS: track C is judged empirically, see [`../docs/tracks.md`](../docs/tracks.md).
