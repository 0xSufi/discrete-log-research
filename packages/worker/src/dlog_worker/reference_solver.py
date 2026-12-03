"""Optimized BSGS used by the deterministic no-LLM integration mode."""

from math import isqrt


def solve(p: int, g: int, h: int) -> int:
    # g generates the subgroup of prime order q = (p - 1) / 2 (safe prime p), so the
    # logarithm lies in [0, q): size the baby-step table by q, not by p.
    q = (p - 1) // 2
    m = isqrt(q) + 1
    table = {}
    value = 1
    for exponent in range(m):
        if value not in table:
            table[value] = exponent
        value = value * g % p

    giant_step = pow(pow(g, m, p), -1, p)
    gamma = h
    for giant in range(m + 1):
        if gamma in table:
            return giant * m + table[gamma]
        gamma = gamma * giant_step % p
    raise ValueError("no discrete logarithm found")
