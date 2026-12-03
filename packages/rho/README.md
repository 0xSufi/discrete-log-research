# dlog-rho

The generic-group Pollard rho track.

- **Solver improvement.** A solver is a complete `solve(G, g, h) -> int` that may only use the group oracle. `policy` statically rejects code outside the contract (disallowed imports, I/O, introspection). `runner` executes candidates in a separate, resource-limited process, and `stats` compares mean group operations against the parent with a 95% confidence interval; a candidate is accepted at 3% fewer operations with the interval above 1. `brief.md` is the contract given to models.
- **Pooled distinguished points.** `distributed` defines the shared r-adding walk and distinguished-point rule for one task, so that walkers anywhere (Python workers or the browser's Web Worker) follow the same function and the coordinator detects collisions between them.
- `groups` generates safe-prime groups from 16 to 96 bits; `solvers/` holds the baselines.
- **Real-curve track.** `curves` registers secp256k1 and the NIST curves P-256/secp256r1 and P-384/secp384r1 with points encoded as integers (`2x + parity`), so the same oracle, walk code and policy apply to the real groups. Challenges are self-generated and a full solve is ~2^128-2^192 operations, so this track scores walk quality (ops per step, distinguished-point throughput), never proximity to a break; `solvers/ec_baseline.py` is the reference walker and `scripts/ec_walk_benchmark.py --curve ...` the comparison harness.
