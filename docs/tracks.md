# Research tracks: Lean foundation, discovery loop, rho-v1

All three tracks run through the existing FastAPI coordinator (`dlog-server`). A web contributor
needs only a handle and a worker:

```bash
dlog-worker --server URL --contributor HANDLE --name NAME --mode conjecture   # track B
dlog-worker --server URL --contributor HANDLE --name NAME --mode rho          # track C
dlog-worker --server URL --contributor HANDLE --name NAME --mode all          # rotate B and C
dlog-worker ... --mode rho --no-llm --rho-kinds dp,verify                     # CPU only: walk DPs, verify
```

LLM settings:
- The LLM is any OpenAI-compatible endpoint (`--llm-base-url`, `--model`).
- The demo used `qwen3.8-flash-next` served by a local OpenAI-compatible endpoint.
- Thinking mode is off by default (`DLOG_LLM_THINKING=1` enables it). With thinking on, the model spent its whole token budget reasoning and returned empty answers.

Candidates run in the same Docker sandbox as the safe-prime track. Use `--unsafe-subprocess` for
development only.

## A. Lean foundation — proved vs hypothesised

See [`lean/README.md`](../lean/README.md) for the theorem-by-theorem map to the paper
(I. Semaev, arXiv:1504.01175v1). In summary:

- **Proved (no extra axioms):**
  - `S₃` correctness and symmetry for binary curves (`S3_iff`, `S3_symmetric`).
  - Weil descent for the chained system, both generic and for the note-7 layout (`weil_descent`, `chain_solves_iff`, `note7_descent`).
  - Index-calculus soundness (`index_calculus_sound`).
  - The Lean certificate for the note-7 relation (`Semaev.Cert.Note7.*`), built with `decide +kernel`, so no `Lean.ofReduceBool`.
  - `S3_frobenius`, a statement not in the paper; see track B.
- **Hypothesised:**
  - The paper's sub-exponential bound `2^{c√(n ln n)}`, `c = √(2/ln 2) ≈ 1.69`, is proved *only conditionally* (`subexp_conditional`, `subexp_asymptotic`).
  - Its hypotheses are `FirstFallDegreeHyp` (Assumption 1, `d_F4 ≤ 4`) and `RandomMappingHyp` (eq. (10)).
  - Both are `def … : Prop` premises, never axioms. They are heuristic and disputed.
- **Tamper test:** `scripts/lean_tamper_test.sh` changes `x2` to `12` in the exported solution. The build then fails with a kernel type mismatch and `ring` failures, and the genuine certificate builds.

## B. Discovery loop (`packages/discovery/src/dlog_discovery`)

### Pipeline

1. **Propose.** The coordinator hands out a job (`POST /api/conjectures/claim`) containing the brief (`dlog_discovery/brief.md`) and the titles and outcomes of earlier conjectures, counterexample values included. The LLM replies with one JSON conjecture.
2. **Parse.** `dlog_discovery.schema.validate` accepts these fields:
   - quantities `fb_size`, `decomp2_count`, `decomp3_count`, `unsat_degree`;
   - factor-base kinds `lowdeg`, `shifted`, `random` (fixed seeds 0, 1, 2), `frobenius`, and `power_image` (`{v^e}`, not a subspace);
   - a relation and an integer expression or a second factor base;
   - `n_range ⊆ [8, 16]`.
   Expressions use a whitelisted AST: no names besides `n`/`k`, and no calls besides `pow2`, `ceil_div`, `min`, `max`.
3. **Falsify** (`falsify.py`). Every instance in the range is checked exhaustively with table-driven GF(2ⁿ) arithmetic (`dlog_discovery.field`, built on `dlog_algebra.fields`). `unsat_degree` runs Boolean XL on the Weil-descent system of sampled non-decomposable targets (seeded).
4. **Lean statement** (`lean_gen.py`). A survivor is restated against the computable definitions in `lean/Semaev/Finite.lean`, as the conjunction of its instances with `n ≤ 10` (`decomp2`), `n ≤ 9` (`decomp3`) or `n ≤ 16` (`fb_size`).
5. **Prove.** Up to 2 LLM proof attempts are made, then the evaluation portfolio: `decide +kernel` with a 90 s cap, then `native_decide`. Tactics containing `sorry`, `admit`, `axiom`, `unsafe`, `extern`, `implemented_by` or meta-programming keywords are refused before Lean runs.
6. **Check.** Each attempt runs `lake env lean` on the rendered file. A proof counts only if Lean exits 0 and `#print axioms` lists nothing beyond `propext`/`Classical.choice`/`Quot.sound` and `native_decide`'s own auxiliary axiom.
7. **Store and re-check.** `POST /api/conjectures` stores the record: spec, status, counterexample, falsification log, Lean statement, proof file, axioms, attempts, model and seeds. The coordinator does not trust the worker:
   - A *falsified* claim is re-evaluated on its counterexample instance.
   - A *proved* claim is re-rendered from the parsed spec and re-checked with Lake on the coordinator.
   Only these two outcomes earn ranking points (+15 / +30). `survived`, `open` and `invalid` earn nothing.

Read endpoints:
- `GET /api/conjectures` (counts and a list)
- `GET /api/conjectures/{id}` (full record, including the proof file and `statement_latex`,
  the parsed spec rendered as a LaTeX formula by `dlog_discovery.latex`; the dashboard
  typesets it with a vendored KaTeX and falls back to the plain-text statement)

The dashboard section is *Conjectures*.

### Results: 26 conjectures end to end (two workers, `qwen3.8-flash-next`)

| Outcome | Count |
|---|---|
| falsified | 22 |
| proved | 2 |
| survived (empirical only) | 1 |
| invalid (schema) | 1 |

**What was discovered (honest summary).**

- **A Lean-proved statement not in the paper.** Conjecture #14, proposed by the model, claims that the Frobenius-twisted factor base `span{1, α², α⁴}` has exactly as many `t = 2` decomposable targets as `span{1, α, α²}` (both 30 at `n = 8`). The coordinator lake-checked it as an instance via `native_decide`.
  - The reason is structural. I proved the general statement by hand in `lean/Semaev/S3.lean`:
    `S3_frobenius : S₃(B², x₁², x₂², x₃²) = S₃(B, x₁, x₂, x₃)²` (characteristic 2), with `S3_frobenius_iff`. Its axioms are only `propext`, `Classical.choice`, `Quot.sound`.
  - For `B ∈ F₂` (here `B = 1`) the decomposition set of `{v²}` is therefore the Frobenius image of that of `V`, for every `n`.
  - This is a small observation, not a speed-up: Frobenius-equivalent factor bases are interchangeable. The model found the instance; the generalisation was written by hand.
- **Basis choice matters, and in no consistent direction** (falsified conjectures #1, #5, #22, #24, #26, plus proved instance #25).
  - At `n = 8, k = 4`: `span{α, …, α⁴}` decomposes 75 targets, `span{1, …, α³}` decomposes 93, and a power image `{v³}` decomposes 101 (#8, #11).
  - At `n = 10` the shifted basis beats the low-degree one, 123 vs 120 (#24).
  - So the paper's preference for low-degree bases is not uniformly optimal for `t = 2` counts. This is evidence, not a theorem; only the `n = 8` value 75 is Lean-proved (#25).
- **All proposed closed-form count formulas were false** (#3, #4, #6, #9, #12, #13, #15, #17, #18, #20), usually by a large margin. Typical counts sit well below the random-mapping estimate `min(2ⁿ, |V|²/2)`. For example, `n = 8, k = 4` gives 93, against the 120 predicted by #4 and #6.
- **XL degree.**
  - #21 claimed exact degree 3 and was falsified: degree 2 already gives a contradiction for sampled non-decomposable targets at `n = 8`.
  - #23 (`unsat_degree ≤ k + 2` for small `k`) survived on `n = 8..10`. `n ≥ 11` is beyond the Python XL limit, so it stays *survived*, with no Lean statement for this empirical quantity.

No proposed statement about fall degree or regularity degree of chained-`S₃` systems was proved.
Nothing found here bears on the disputed `d_F4 ≤ 4` hypothesis.

### Prime-field (F_p) conjectures

A conjecture may set `"field": "Fp"`: p is the least prime ≥ 2^n, the curve is the short
Weierstrass `y² = x³ + x + 1`, and the factor base is the classic interval
`{"kind": "interval", "k": ...}` = {2, …, 2^k} of candidate x-coordinates (the standard
prime-field choice — unlike the binary track's F₂-subspaces). Quantities: `fb_size` and
`decomp2_count` via Semaev's S₃ for short Weierstrass curves; the degenerate identically-zero
S₃ counts no targets (one convention, shared by every implementation). Three independent
implementations agree on the values: `dlog_discovery.primefield` (falsification), the
browser re-check (`refute-check.js`), and `lean/Semaev/FiniteP.lean` — core-only, no Mathlib,
so conjecture checks build in seconds. Lean instance statements cap decomp counts at n ≤ 12.

### General proofs (proof_scope = "general")

Next to the decide/native_decide instance portfolio, a worker may submit
`"proof_scope": "general"` with tactics proving the conjecture's *general* form: ONE
universally quantified statement `∀ n, lo ≤ n → n ≤ hi → <claim n>` over the full range,
with the modulus/prime and factor base computed from n by parametric Lean definitions
(`modulusOf`, `primeOf`, `lowdegFB`, `shiftedFB`, `frobeniusFB`, `intervalFB` — pinned to the
Python tables by build-time `rfl` examples and tests). The coordinator renders the statement
itself from the parsed spec (worker-supplied statements are never trusted) and lake-checks
the tactics with the same axiom whitelist; the proof-tactic allowlist grows `intro`,
`interval_cases` and bound-variable names, still no identifiers/strings/#-commands. Random
factor bases have no general form; shifted bases must keep `s + k − 1 < n` over the range.
General proofs earn **60 points** (vs 30) and are labelled `proved · general`.

## C. rho-v1: Pollard rho with distinguished points

### Setup

- **Groups.** Safe-prime subgroups of prime order `q = (p−1)/2`.
  - 40-bit groups for candidate evaluation: 16 public cases, and 48 fresh hidden cases per verification (4 groups × 12 targets).
  - 48/56/64-bit groups for distributed tasks.
- **Metric.** The number of group operations, counted by a generic-group oracle (`dlog_rho/child.py`), reported alongside wall time:
  - `mul`/`sqr` cost 1;
  - `pow` is charged as square-and-multiply;
  - `inv` costs as much as `pow(q−1)`.
  The modulus is hidden. A static policy (`dlog_rho/policy.py`) blocks introspection, so solvers cannot do arithmetic outside the oracle.
- **Baseline champion** (`dlog_rho/solvers/baseline_rho.py`): an r-adding walk with `r = 20` and distinguished points (`θ = 2⁻⁸`), with no Floyd/Brent cycle detection; overlong walks are abandoned.
- **Distributed.** The coordinator holds `rho_tasks`. Workers claim a `dp-walk` and run walks with the task's shared r-adding table, derived from `walk_seed`. They submit `(x, a, b)` with `x = gᵃhᵇ` distinguished (`POST /api/rho/tasks/{id}/points`). The coordinator:
  - verifies every point;
  - detects collisions;
  - computes `x = (a₂ − a₁)/(b₁ − b₂) mod q`;
  - accepts only if `pow(g, x, p) == h`.
- **Acceptance (independent verification).** A candidate's verifier is a different worker, running parent and candidate on fresh hidden cases. The coordinator recomputes the mean-ops ratio and its 95% CI (delta method on the log ratio, Welch df) from the per-case counts. It accepts only if the ratio is at least 1.03, the CI's lower end is above 1, and every case is correct.
- **BSGS fix.** `default_solver.py`, `reference_solver.py` and `bsgs_generic.py` now size the baby-step table by `m = ⌊√q⌋ + 1` with `q = (p−1)/2` (was `√(p−1)`). `tests/test_bsgs_fix.py` checks the table size and the extreme exponents.

### Results

**Fair comparison, rho vs BSGS** (`scripts/rho_benchmark.py`): 240 deterministic 40-bit cases (10 groups × 24 targets, label `report-v1`), all 240/240 correct, ratio relative to BSGS:

| Solver | Mean group ops (95% CI) | Ops / √(πq/2) | Ratio vs BSGS (95% CI) |
|---|---|---|---|
| BSGS, table sized by q | 912,992 (886,767 – 939,216) | 1.19 | 1 |
| rho baseline (r=20, θ=2⁻⁸) | 917,899 (853,807 – 981,990) | 1.19 | 0.995 (0.922 – 1.073) |
| rho champion #2 (r=50, θ=2⁻¹⁰) | 825,252 (768,612 – 881,891) | 1.07 | **1.106 (1.027 – 1.192)** |

- **Baseline vs BSGS.** The baseline rho is statistically level with BSGS in operations: it loses about 23% to the `G.pow` cost of each fresh walk start (about 60 operations per 256-step walk).
- **Champion.** It was found by the LLM worker and makes walk starts rarer. It is the only candidate whose CI lies above 1 on the independent 240-case suite.
- **Hidden-suite estimate was optimistic.** The hidden-suite estimate for #2 (1.35, CI 1.08–1.69, 48 cases) was optimistic. Rho has about 50% per-run spread, so 48-case CIs are wide. Future campaigns should verify on 200 or more cases.
- **Wall time** is roughly equal for all three (≈190 ms per case in Python).

**LLM candidate experiments** (12 candidates, #2–#13, author `alice`, verifier `bob`). Full table below. Summary:
- 1 accepted (#2).
- 1 superseded (#3, a 4-partition walk, 0.68× — worse).
- 8 rejected in total, counting #12 below. Three of them (#4, #9, #10) had byte-different code but *identical* operation counts on all 48 hidden cases, and #8 matched on 45/48. The model's description, e.g. "Teske-style mixed walk", did not match what its code did.
- 2 crashed on the generic-group policy (no `solve`).
- #12 (*distinguished-point restarts*) was verified last and rejected: 1.015, CI 0.81–1.28.

**Distributed DP collisions:**
- The 48-bit task was solved at 0.65× and the 56-bit task at 0.09× the expected `√(πq/2)` steps. The 56-bit result was an early (lucky) collision.
- A 30-trial calibration of the same walker on 40-bit groups gives mean 0.90 ± 0.18 × `√(πq/2)`, minimum 0.11.
- The 64-bit task was solved by two workers pooling 115,158 distinguished points: 1.90×10⁹ walk steps, 0.61× expected. The coordinator checked `pow(g, x, p) == h`.

### Real-curve track (secp256k1, P-256, P-384)

`dlog_rho/curves.py` registers real curve groups (order `N`, generator `G`) as first-class
oracle kinds for the same sandboxed evaluator: secp256k1 and the NIST curves P-256 and P-384
(SEC names secp256r1/secp384r1 and NIST names nistp256/nistp384 resolve as aliases). Cases
carry the curve key as `"kind"`; elements are points encoded as integers `2x + parity`
(infinity encodes as `0`), so r-adding walk solvers — `x & mask`, `x % R`, distinguished-point
tests — run unchanged. `mul` is a point addition, `pow` is double-and-add charged as
square-and-multiply, and `inv` (negation) costs 1. Every registered curve is tested against
its defining identities with a raw double-and-add ladder, so a mistyped group order cannot
pass.

Challenges are self-generated (`h = x·G` for a random, never-stored `x`); no external keys or
signatures are ever targets. A full solve is ~2^128.3 group operations on the 256-bit curves
(~2^192.3 on P-384; see `expected_steps()`), so `all_correct` is never the metric here. The
track measures algorithmic improvement: ops per walk step, walk-table setup cost, and
distinguished-point throughput, all counted by the same oracle. The scoreboard framing is
"fraction of expected steps", which measures walk quality, not proximity to a break.

Local walk benchmarks: `scripts/ec_walk_benchmark.py --curve p256 SOLVER...` runs walk solvers
(packaged `ec_baseline` or a file) on deterministic challenges with a fixed step budget and
reports mean ops with 95% CIs, ops per step, steps per second and the distinguished-point
rate. Solvers return `(steps << 32) | dps` as telemetry; a solver claiming more steps than its
counted oracle ops is rejected.

Distributed tasks: `POST /api/rho/tasks` with `{"kind": "secp256k1"}` (or `p256`, `p384`; admin)
opens a pooled walk on the real curve (default θ = 2^-16, so a ~6k steps/s Python walker
contributes a point every ~11 s). Workers walk it with `run_walks_ec`; points are checked
cheaply on submission (valid encoding, distinguished), a deterministic ~1/32 sample is fully
verified, and both sides of every collision always are — a forged point can waste walk effort
but can never forge a solution, since a collision only counts if the candidate logarithm
passes `encode(x·G) == h`. The dashboard labels these tasks with the curve's display name and
shows the same fraction-of-expected-steps bar with an explicit walk-quality caveat; the in-tab
browser walker walks them too (`dp-ec-worker.js`, CPU): a bit-exact port of the Python
walk — encoded points, shared table, same partition and mask — with Montgomery batch inversion
across ~48 parallel walks and chained walk starts (`start_i = start_{i-1} + (G + H)`), so a
visitor tab does tens of thousands of curve steps per second and its points collide with
Python walkers'. An optional WebGPU compute walker (`dp-ec-gpu-worker.js`) runs the same walk
on the GPU when available: 16-bit-limb arithmetic with Barrett reduction and binary-GCD
inversion, batched per-thread inversions, and CPU-precomputed initial starts. It falls back to
the CPU worker on setup or shader failure; the host and the coordinator verify returned points. The admin panel
creates them from the "Rho puzzles" kind selector.

**Curve improvement campaigns.** Each registered curve has its own champion lineage
(`rho_curve_campaign`), seeded from `dlog_rho.solvers/ec_baseline.py`. Workers claim
`--rho-kinds ec-improve` (any curve, fewest experiments first) or `improve-<curve>`
(aliases resolve); the payload carries deterministic public challenges from the curve
registry and `dlog_rho/brief_ec.md`, which states the telemetry contract: solving is never
the objective, `solve(G, g, h)` walks a fixed step budget and returns
`(steps << 32) | distinguished_points`. `compare_generic` reports **group operations per
walk step** with per-case steps/dps parsed from the child telemetry. Acceptance is
recomputed by the coordinator from the verifier's per-case counts: mean ops-per-step ratio
≥ the campaign threshold with its 95% CI (delta method) entirely above 1, verifier ≠ author,
telemetry sanity `0 < steps ≤ ops` and `dps ≤ steps` (impossible telemetry is a 422, not a
rejection), and supersession against the per-curve champion, which only moves on acceptance.
Honest caveat: unlike the safe-prime track, correctness cannot be re-derived for curve cases
(a solve is ~2^128 ops), so walk counts are self-reported telemetry bounded by the oracle's
counted operations; high-stakes acceptance would add verified distinguished-point samples.
The dashboard shows a champion card per curve and suite labels in the experiments table.

**Running a real-curves-only campaign.** The toy safe-prime groups stay in the code on
purpose: they are the evaluation harness (solver candidates are verified on hidden groups
small enough to actually solve, which real curves can never be). But a coordinator's *live
campaign* can be all real curves:

1. In `#/admin`, uncheck "Open the next rho puzzle automatically after each solve" (the
   `auto_tasks` setting) so no new safe-prime puzzles appear after solves.
2. Delete any open safe-prime puzzles in the same "Rho puzzles" panel.
3. Open one walk per curve of interest (`secp256k1`, `p256`, `p384`) from the same panel or
   via `POST /api/rho/tasks`.

The shared-puzzles section then shows only real-curve tasks, walked by Python workers
(`dlog-worker --mode rho`); rankings and points continue to accrue from verified points.

## Reproducing

```bash
cd lean && lake build && lake env lean AxiomCheck.lean && cd ..
scripts/lean_tamper_test.sh
.venv/bin/python -m pytest -q
DLOG_ADMIN_KEY=k dlog-server --port 8010 --database data/demo/tracks-demo.db
curl -X POST localhost:8010/api/rho/tasks -H 'X-Admin-Key: k' -H 'Content-Type: application/json' -d '{"bits": 48}'
dlog-worker --server http://127.0.0.1:8010 --contributor alice --name a --mode all --rho-kinds verify,improve
dlog-worker --server http://127.0.0.1:8010 --contributor bob   --name b --mode all --rho-kinds verify,dp,improve
scripts/rho_benchmark.py bsgs_generic baseline_rho exp:2 --groups 10 --targets 24
scripts/tracks_report.py http://127.0.0.1:8010
```

## Generated results (`scripts/tracks_report.py`, demo coordinator `data/demo/tracks-demo.db`)

### Conjectures (26 run end to end: {"falsified": 22, "invalid": 1, "proved": 2, "survived": 1})

| # | Status | Quantity / relation | Evidence | Title |
|---|---|---|---|---|
| 1 | falsified | `decomp2_count == {"factor_base": {"kind": "lowdeg", "k": "ceil(n/2)"}}`, n∈[8, 16] | n=8: lhs=75, rhs=93 | Shifted Basis Decomposition Count |
| 2 | falsified | `decomp2_count >= {"factor_base": {"kind": "lowdeg", "k": 4}}`, n∈[12, 12] | n=12: lhs=119, rhs=128 | Power-Image Factor Bases Exhibit Higher Decomposition Rates Than Low-D |
| 3 | falsified | `decomp2_count == {"expr": "pow2(2 * ceil_div(n, 2)) // pow2(n)"}`, n∈[8, 16] | n=8: lhs=93, rhs=1 | Frobenius Basis Decomposition Efficiency |
| 4 | falsified | `decomp2_count == {"expr": "2**k * (2**k - 1) // 2"}`, n∈[8, 16] | n=8: lhs=93, rhs=120 | Frobenius Basis Decomposition Count Formula |
| 5 | falsified | `decomp2_count == {"factor_base": {"kind": "lowdeg", "k": "ceil(n/2)", "shift"`, n∈[8, 16] | n=8: lhs=75, rhs=93 | Shifted Basis Decomposition Count |
| 6 | falsified | `decomp2_count == {"expr": "(2**(2*ceil_div(n,2)) - 2**ceil_div(n,2)) // 2"}`, n∈[8, 16] | n=8: lhs=99, rhs=120 | Subspace Symmetry in Decomposition Counts |
| 7 | invalid | `?  ""`, n∈None | rejected by coordinator: factor_base has unknown keys ['base_kind'] | XL Degree for Power-Image Factor Bases |
| 8 | falsified | `decomp2_count <= {"factor_base": {"kind": "lowdeg", "k": "ceil(n/2)"}}`, n∈[8, 16] | n=8: lhs=101, rhs=93 | Power-Image Factor Base Decomposition Bound |
| 9 | falsified | `decomp2_count == {"expr": "pow2(n//2) * pow2(n//2) + pow2(n//2)"}`, n∈[8, 16] | n=8: lhs=99, rhs=272 | Random Subspace Decomposition Count |
| 10 | falsified | `decomp2_count == {"expr": "16"}`, n∈[8, 8] | n=8: lhs=93, rhs=16 | Decomposition Count Monotonicity for Low-Degree Subspaces |
| 11 | falsified | `decomp2_count == {"factor_base": {"kind": "lowdeg", "k": "n"}}`, n∈[8, 16] | n=8: lhs=101, rhs=256 | Power-Image Factor Base Decomposition Count |
| 12 | falsified | `decomp2_count == {"expr": "2**k"}`, n∈[8, 16] | n=8: lhs=93, rhs=16 | Zero-Density of Decomposable Targets in Low-Degree Subspaces |
| 13 | falsified | `decomp2_count == {"expr": "pow2(n) - pow2(n - ceil_div(n, 2)) + 1"}`, n∈[8, 16] | n=8: lhs=93, rhs=241 | Exact Decomposition Count for Low-Degree Subspaces |
| 14 | proved | `decomp2_count == {"factor_base": {"kind": "lowdeg", "k": 3}}`, n∈[8, 8] | Lean: propext, native_decide aux | Frobenius Basis Decomposition Count vs Low-Degree |
| 15 | falsified | `decomp2_count <= {"expr": "ceil(n/2) * (ceil(n/2) - 1) // 2"}`, n∈[8, 16] | n=8: lhs=75, rhs=6 | Shifted Basis Decomposition Bound |
| 16 | falsified | `decomp2_count >= {"factor_base": {"kind": "frobenius", "k": "ceil(n/2)", "pow`, n∈[8, 16] | n=8: lhs=75, rhs=93 | Shifted Basis Decomposition Bound via Frobenius Power |
| 17 | falsified | `decomp2_count == {"expr": "2 * ceil_div(n, 2) * (pow2(n) - 1) // (pow2(ceil_d`, n∈[8, 16] | n=8: lhs=75, rhs=136 | Shifted Basis Decomposition Count Correction |
| 18 | falsified | `decomp2_count <= {"expr": "2 * pow2(k) ** 2 // pow2(n) + 2 * pow2(k)"}`, n∈[8, 16] | n=8: lhs=75, rhs=34 | Shifted Basis Decomposition Count Bound |
| 19 | falsified | `decomp2_count < {"factor_base": {"kind": "lowdeg", "k": "n - 2"}}`, n∈[8, 16] | n=8: lhs=256, rhs=256 | Shifted Basis Decomposition Count Bound via Low-Degree Subspace |
| 20 | falsified | `decomp2_count == {"expr": "(pow2(ceil_div(n,2)) * (pow2(ceil_div(n,2)) - 1)) `, n∈[8, 16] | n=8: lhs=101, rhs=120 | Decomposition Count of Power-Image Factor Bases |
| 21 | falsified | `unsat_degree == {"expr": "3"}`, n∈[8, 16] | n=8: lhs=2, rhs=3 | XL Degree for Low-Degree Factor Bases |
| 22 | falsified | `decomp2_count == {"factor_base": {"kind": "lowdeg", "k": "ceil(n/2)"}}`, n∈[8, 16] | n=8: lhs=75, rhs=93 | Shifted Basis Decomposition Count Scaling |
| 23 | survived | `unsat_degree <= {"expr": "k + 2"}`, n∈[8, 16] | Python checks passed on the evaluable range; no Lean statement | XL Degree Bound for Small Subspaces |
| 24 | falsified | `decomp2_count < {"factor_base": {"kind": "lowdeg", "k": 4}}`, n∈[8, 16] | n=10: lhs=123, rhs=120 | Upper Bound on Decomposition Count for Shifted Subspaces |
| 25 | proved | `decomp2_count == {"expr": "75"}`, n∈[8, 8] | Lean: propext, native_decide aux | Shifted Basis Decomposition Count Correction |
| 26 | falsified | `decomp2_count < {"factor_base": {"kind": "shifted", "k": 4, "shift": 1}}`, n∈[8, 16] | n=8: lhs=93, rhs=75 | Shifted Basis Decomposition Count vs Low-Degree Subspace |

### rho-v1 experiments (champion #2)

| # | Status | Hidden-suite ops ratio (95% CI) | Idea (model's own description) |
|---|---|---|---|
| 1 | baseline | — | Pollard rho, r-adding walk (r = 20), distinguished points (theta = 2^-8) |
| 2 | accepted | 1.353 (1.084–1.688) | increase R to 50 and THETA_BITS to 10 to improve collision probability and reduce walk length variance |
| 3 | superseded | 0.675 (0.552–0.825) | switch to a parallel-rho (BSSW) strategy with fixed multi-tables and a hash-based distinguished point to incre |
| 4 | rejected | 1.000 (0.821–1.218) | use precomputed table entries to avoid repeated pow calls and optimize distinguished point check |
| 5 | crashed | — | rho proposal failed |
| 6 | rejected | 1.034 (0.831–1.287) | use a larger table size R=200 to reduce average walk length before hitting a distinguished point |
| 7 | rejected | 0.783 (0.627–0.977) | use a larger table R=120 and tighter DP mask THETA_BITS=8 to reduce average walk length and collision detectio |
| 8 | rejected | 1.000 (0.797–1.255) | use a fixed partition based on the last 10 bits of x, and reduce max_len to 10 << THETA_BITS to lower variance |
| 9 | rejected | 1.000 (0.793–1.261) | use Teske-style mixed walk with squaring steps to reduce group operation cost |
| 10 | rejected | 1.000 (0.834–1.199) | use distinguished points to restart walks instead of fresh random starts, reducing pow calls and total ops |
| 11 | rejected | 0.947 (0.772–1.161) | increase R to 60 and THETA_BITS to 9 to improve collision probability and reduce walk length variance |
| 12 | rejected | 1.015 (0.806–1.279) | replace random restarts with distinguished-point restarts to avoid expensive G.pow calls, lowering per-walk op |
| 13 | crashed | — | rho proposal failed |

### Distributed distinguished-point tasks

| Task | Group | Status | DPs | Steps | Expected √(πq/2) | Workers |
|---|---|---|---|---|---|---|
| 1 | 48-bit, r=32, θ=2^-10 | solved | 4256 | 8,233,414 | 12,642,117 | bob-gpu (4256) |
| 2 | 56-bit, r=32, θ=2^-12 | solved | 3172 | 16,350,684 | 176,902,641 | bob-gpu (3172) |
| 3 | 64-bit, r=32, θ=2^-14 | solved | 115158 | 1,901,859,329 | 3,116,758,281 | bob-gpu (63158), alice-ws (52000) |
