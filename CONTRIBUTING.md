# Contributing to the code

Research contributions (conjectures, solvers, compute) go through a coordinator; see
[docs/workers.md](docs/workers.md). This file is about changes to the code.

- One package per concern, under `packages/`. Keep dependencies pointing the same way as in the README; `dlog_common` must stay free of dependencies.
- Run `pytest -q` from the repository root. Tests that need Lean are skipped unless `lean/` is built.
- Anything the coordinator accepts from the network is untrusted: validate it, bound its cost, and re-check claimed results instead of trusting them.
- Do not weaken the Lean proof grammar in `packages/discovery/src/dlog_discovery/lean_gen.py` or the rho solver policy without a test showing the new form is safe.
- The web interface has no build step. Keep it plain HTML, CSS and JS.
