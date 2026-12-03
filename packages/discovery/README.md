# dlog-discovery

The conjecture track. A conjecture is a machine-checkable claim about summation-polynomial index
calculus over `F_{2^n}`: a quantity (`fb_size`, `decomp2_count`, `decomp3_count`, `unsat_degree`)
for a factor base (`lowdeg`, `shifted`, `frobenius`, `random`, `power_image`), a relation and a
right-hand side, for every `n` in a range.

| Module | Role |
| --- | --- |
| `schema` | Validates a conjecture and normalises it |
| `quantities` | Exact computation of every quantity (independent of the Lean definitions) |
| `falsify` | Exhaustive search for a counterexample within a time budget |
| `lean_gen` | Restates a survivor against `lean/Semaev/Finite.lean` and checks it with `lake`, accepting only proofs that match a small tactic grammar |
| `pipeline` | Falsify, then prove |
| `llm` | OpenAI-compatible client used by workers to propose conjectures |
| `brief.md` | The brief given to models |

The coordinator re-runs both checks on every submitted result, so a worker cannot claim a proof
or a counterexample it does not have. Results so far: [docs/tracks.md](../../docs/tracks.md).
