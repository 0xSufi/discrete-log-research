"""rho-v1 baseline champion: Pollard rho with an r-adding walk (r = 20) and distinguished points.

Many short walks start at h * g^a0; each walk takes r-adding steps x <- x * M_j with
M_j = g^{a_j} h^{b_j}, j = x mod r, until it hits a distinguished point (low THETA_BITS bits zero,
i.e. a fraction theta = 2^-THETA_BITS of the group).  Two walks reaching the same distinguished
point with different h-exponents give the logarithm.  No Floyd/Brent cycle detection is used;
walks longer than 20/theta steps are abandoned.
"""
import random

R = 20
THETA_BITS = 8


def solve(G, g, h):
    q = G.order
    rng = random.Random(G.seed)
    mask = (1 << THETA_BITS) - 1
    max_len = 20 << THETA_BITS
    steps_a = [rng.randrange(q) for _ in range(R)]
    steps_b = [rng.randrange(q) for _ in range(R)]
    table = [G.mul(G.pow(g, a), G.pow(h, b)) for a, b in zip(steps_a, steps_b)]
    seen = {}
    while True:
        a = rng.randrange(q)
        b = 1
        x = G.mul(h, G.pow(g, a))
        for _ in range(max_len):
            if x & mask == 0:
                break
            j = x % R
            x = G.mul(x, table[j])
            a += steps_a[j]
            b += steps_b[j]
        else:
            continue
        a %= q
        b %= q
        previous = seen.get(x)
        if previous is None:
            seen[x] = (a, b)
            continue
        a2, b2 = previous
        if (b - b2) % q:
            return (a2 - a) * pow(b - b2, -1, q) % q
