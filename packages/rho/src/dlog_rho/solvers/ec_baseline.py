"""Real-curve baseline: Pollard rho r-adding walk with distinguished points, fixed step budget.

Same walk shape as the safe-prime baseline (r = 20, theta = 2^-8, walks abandoned after
20/theta steps), but a full solve on a registered curve is ~2^128-2^192 steps, so this solver
walks exactly STEP_TARGET steps and returns telemetry instead of an answer:

    (steps << 32) | distinguished_points

The evaluator reports that integer as ``answer`` for curve cases; ``correct`` is always
False and is never the metric.  The benchmark compares ops per step, wall time per step and
distinguished-point rate between solvers running the same budget.
"""
import random

R = 20
THETA_BITS = 8
STEP_TARGET = 20000


def solve(G, g, h):
    q = G.order
    rng = random.Random(G.seed)
    mask = (1 << THETA_BITS) - 1
    max_len = 20 << THETA_BITS
    steps_a = [rng.randrange(q) for _ in range(R)]
    steps_b = [rng.randrange(q) for _ in range(R)]
    table = [G.mul(G.pow(g, a), G.pow(h, b)) for a, b in zip(steps_a, steps_b)]
    steps = 0
    dps = 0
    while steps < STEP_TARGET:
        a = rng.randrange(q)
        b = 1
        x = G.mul(h, G.pow(g, a))  # fresh walk start: h + a*G
        for _ in range(max_len):
            if steps >= STEP_TARGET:
                break
            if x & mask == 0:
                dps += 1
                break
            j = x % R
            x = G.mul(x, table[j])
            a += steps_a[j]
            b += steps_b[j]
            steps += 1
    return (steps << 32) | dps
