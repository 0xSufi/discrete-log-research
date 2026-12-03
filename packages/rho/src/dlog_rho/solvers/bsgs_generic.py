"""Baby-step giant-step in the generic-group model, table sized by the subgroup order q."""
from math import isqrt


def solve(G, g, h):
    q = G.order
    m = isqrt(q) + 1
    table = {}
    value = G.identity
    for exponent in range(m):
        table.setdefault(value, exponent)
        value = G.mul(value, g)
    giant = G.pow(g, q - m)  # g^{-m}
    gamma = h
    for i in range(m + 1):
        if gamma in table:
            return (i * m + table[gamma]) % q
        gamma = G.mul(gamma, giant)
    raise ValueError("no logarithm found")
