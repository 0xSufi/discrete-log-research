# dlog-rho

The generic-group Pollard rho track.

- **Solver improvement.** A solver is a complete `solve(G, g, h) -> int` that may only use the group oracle. `policy` statically rejects code outside the contract (disallowed imports, I/O, introspection). `runner` executes candidates in a separate, resource-limited process, and `stats` compares mean group operations against the parent with a 95% confidence interval; a candidate is accepted at 3% fewer operations with the interval above 1. `brief.md` is the contract given to models.
- **Pooled distinguished points.** `distributed` defines the shared r-adding walk and distinguished-point rule for one task, so that walkers anywhere (Python workers or the browser's Web Worker) follow the same function and the coordinator detects collisions between them.
- `groups` generates safe-prime groups from 16 to 96 bits; `solvers/` holds the baselines.
