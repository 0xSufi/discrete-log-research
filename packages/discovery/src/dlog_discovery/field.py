"""Table-driven GF(2^n) arithmetic for 8 <= n <= 16 (bit-mask encoding, as in dlog_algebra)."""
from __future__ import annotations

from functools import lru_cache

from dlog_algebra.fields import GF2Extension

# Irreducible polynomials (bit masks) used by the discovery suite; verified at construction.
MODULI = {
    8: 0x11B, 9: 0x211, 10: 0x409, 11: 0x805, 12: 0x1009, 13: 0x201B, 14: 0x4021, 15: 0x8003,
    16: 0x1002B,
}


class Field:
    def __init__(self, n: int):
        if n not in MODULI:
            raise ValueError(f"n must be in {sorted(MODULI)}")
        self.n = n
        self.modulus = MODULI[n]
        self.ext = GF2Extension(self.modulus)  # checks irreducibility
        self.size = 1 << n
        order = self.size - 1
        generator = next(g for g in range(2, self.size) if self._is_generator(g, order))
        self.exp = [0] * (2 * order)
        self.log = [0] * self.size
        value = 1
        for i in range(order):
            self.exp[i] = self.exp[i + order] = value
            self.log[value] = i
            value = self.ext.multiply(value, generator)
        # solutions of W^2 + W = d  (d with trace 0 has two roots w, w + 1)
        self.artin = {}
        for w in range(self.size):
            self.artin.setdefault(self.mul(w, w) ^ w, w)

    def _is_generator(self, g: int, order: int) -> bool:
        for prime in GF2Extension._prime_factors(order):
            if self.ext.power(g, order // prime) == 1:
                return False
        return True

    def mul(self, a: int, b: int) -> int:
        if a == 0 or b == 0:
            return 0
        return self.exp[self.log[a] + self.log[b]]

    def inv(self, a: int) -> int:
        return self.exp[(self.size - 1 - self.log[a]) % (self.size - 1)]

    def div(self, a: int, b: int) -> int:
        return self.mul(a, self.inv(b))

    def pow(self, a: int, e: int) -> int:
        result = 1
        for _ in range(e):
            result = self.mul(result, a)
        return result

    def s3(self, B: int, x1: int, x2: int, x3: int) -> int:
        p = self.mul(x1, x2) ^ self.mul(x1, x3) ^ self.mul(x2, x3)
        return self.mul(p, p) ^ self.mul(self.mul(x1, x2), x3) ^ B

    def quadratic_roots(self, a: int, b: int, c: int) -> list[int]:
        """Roots of a Z^2 + b Z + c = 0."""
        if a == 0:
            if b == 0:
                return list(range(self.size)) if c == 0 else []
            return [self.div(c, b)]
        if b == 0:  # Z^2 = c/a has the unique square root
            d = self.div(c, a)
            return [self.pow(d, 1 << (self.n - 1)) if False else self._sqrt(d)]
        ratio = self.div(b, a)
        delta = self.div(self.mul(a, c), self.mul(b, b))
        w = self.artin.get(delta)
        if w is None:
            return []
        return [self.mul(ratio, w), self.mul(ratio, w ^ 1)]

    def _sqrt(self, d: int) -> int:
        if d == 0:
            return 0
        return self.exp[(self.log[d] * (self.size // 2)) % (self.size - 1)]

    def s3_roots(self, B: int, x1: int, x2: int) -> list[int]:
        """All Z with S3(x1, x2, Z) = 0: (x1+x2)^2 Z^2 + x1 x2 Z + (x1 x2)^2 + B = 0."""
        s = x1 ^ x2
        prod = self.mul(x1, x2)
        return self.quadratic_roots(self.mul(s, s), prod, self.mul(prod, prod) ^ B)


@lru_cache(maxsize=None)
def field(n: int) -> Field:
    return Field(n)
