"""Baseline baby-step giant-step solver for a prime-order subgroup."""

from math import isqrt


def solve(p: int, g: int, h: int) -> int:
    """Return x such that pow(g, x, p) == h."""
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

    for giant in range(m + 1):
        giant_value = pow(g, giant * m, p)
        gamma = h * pow(giant_value, -1, p) % p
        if gamma in table:
            return giant * m + table[gamma]
    raise ValueError("no discrete logarithm found")
