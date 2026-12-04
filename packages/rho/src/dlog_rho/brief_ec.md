# Curve walk research brief

You are improving a Pollard-rho distinguished-point walker that runs on a **real elliptic curve**
(secp256k1, NIST P-256 or P-384 — the job payload says which). Return a complete replacement for
`solver.py`, not a patch and not an explanation.

## Contract

- Implement exactly `solve(G, g, h)`.
- `G` is a counting generic-group oracle for the curve's prime-order group:
  - `G.order` — the group order N; `G.identity` — the encoded point at infinity (0);
  - `G.mul(a, b)` — one point addition; `G.sqr(a)` — one doubling;
  - `G.pow(a, e)` — scalar multiplication, charged `bitlen(e) - 1` doublings + `popcount(e) - 1` additions;
  - `G.inv(a)` — negation, 1 operation; `G.seed` — a per-case seed; `G.ops()` — operations so far.
- Elements are encoded points (`2x + parity`, infinity = 0): plain ints, so you may hash, compare,
  mask (`x & mask`) and partition (`x % R`) them freely. You cannot see the field prime.
- A full discrete-log solve is ~2^128 group operations: **solving is not the objective and
  `correct` is always false.** Instead, walk for a fixed budget and return telemetry:

      return (steps << 32) | distinguished_points

  where `steps` is the number of r-adding walk steps taken and `distinguished_points` the number
  of walk endpoints found. The evaluator checks `0 < steps <= ops` and `dps <= steps` and rejects
  anything else.

## Objective

Minimize **group operations per walk step** relative to the parent solver, measured by an
independent worker on fresh hidden challenges on the same curve. A candidate is accepted when the
mean ops-per-step ratio is at least the campaign threshold with its 95% confidence interval above
1. Walking fewer steps is not an improvement (the metric is a rate); walking the same budget with
fewer operations is — cheaper walk starts, better step tables, less redundant work per step.

## Rules

- Only the Python standard library; the static policy rejects I/O, introspection and imports
  outside the allow-list. Source limit 64 KiB.
- Use `G.seed` for reproducibility where convenient; hidden cases use fresh seeds and fresh `h`.
- Do not exploit the telemetry: claimed steps must reflect real walked steps (each step must cost
  at least one oracle operation, and the verifier recomputes everything from counted operations).
- Output only Python source. Markdown fences are tolerated but discouraged.
