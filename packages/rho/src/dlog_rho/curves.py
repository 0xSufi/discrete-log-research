"""Real-curve group arithmetic for the real-parameter rho track.

Pure-Python affine point arithmetic over short Weierstrass curves y^2 = x^3 + a*x + b,
stdlib only, so the sandboxed evaluator can mount this file next to ``child.py`` inside
the container.  Registered curves: secp256k1 and the NIST curves P-256 (= secp256r1)
and P-384 (= secp384r1); all have p ≡ 3 (mod 4), cofactor 1 and a = -3 or 0.

Points are encoded as integers ``2*x + (y & 1)`` (the point at infinity encodes as 0),
which makes the encoding injective on affine points and lets generic-group solvers
hash, mask and partition elements exactly as in the safe-prime track.

Challenges are self-generated: a case stores ``h = x*G`` for a random ``x`` that is
never recorded.  Solving one is a ~2^128-operation task; the track measures
*algorithmic* improvements (walk structure, ops per step), never proximity to a break.
"""
from __future__ import annotations

import hashlib
import math
import random

Point = tuple[int, int] | None  # affine (x, y); None is the point at infinity


class Curve:
    def __init__(self, key: str, display: str, p: int, a: int, b: int, n: int, gx: int, gy: int):
        if p % 4 != 3:
            raise ValueError("decode() needs p ≡ 3 (mod 4) for square roots")
        self.key, self.display = key, display
        self.P, self.A, self.B, self.N = p, a % p, b, n
        self.G = (gx, gy)
        if not self.on_curve(self.G):
            raise ValueError(f"{key}: generator is not on the curve")

    def on_curve(self, point: Point) -> bool:
        if point is None:
            return True
        x, y = point
        return (y * y - (x * x * x + self.A * x + self.B)) % self.P == 0

    def add(self, a: Point, b: Point) -> Point:
        if a is None:
            return b
        if b is None:
            return a
        x1, y1 = a
        x2, y2 = b
        if x1 == x2:
            if (y1 + y2) % self.P == 0:
                return None
            lam = (3 * x1 * x1 + self.A) * pow(2 * y1, -1, self.P) % self.P
        else:
            lam = (y2 - y1) * pow(x2 - x1, -1, self.P) % self.P
        x3 = (lam * lam - x1 - x2) % self.P
        return x3, (lam * (x1 - x3) - y1) % self.P

    def mul_scalar(self, k: int, point: Point = None) -> Point:
        if point is None:
            point = self.G
        k %= self.N
        result = None
        addend = point
        while k:
            if k & 1:
                result = self.add(result, addend)
            addend = self.add(addend, addend)
            k >>= 1
        return result

    def encode(self, point: Point) -> int:
        if point is None:
            return 0
        x, y = point
        return 2 * x + (y & 1)

    def decode(self, value: int) -> Point:
        if value == 0:
            return None
        x, parity = divmod(value, 2)
        if not 0 < x < self.P:
            raise ValueError("invalid point encoding")
        rhs = (x * x * x + self.A * x + self.B) % self.P
        y = pow(rhs, (self.P + 1) // 4, self.P)
        if y * y % self.P != rhs:
            raise ValueError("encoding is not a curve point")
        if y & 1 != parity:
            y = self.P - y
        return x, y

    def make_case(self, case_id: str, rng: random.Random) -> dict:
        """One self-generated challenge; the exponent is drawn and discarded."""
        x = rng.randrange(1, self.N)
        return {"id": case_id, "kind": self.key, "q": self.N, "g": self.encode(self.G),
                "h": self.encode(self.mul_scalar(x)), "seed": rng.getrandbits(48)}

    def make_cases(self, label: str, *, groups: int = 1, targets: int = 4) -> list[dict]:
        """Deterministic self-generated challenges; the exponent is never stored."""
        seed = int.from_bytes(hashlib.sha256(f"rho-ec:{self.key}:{label}".encode()).digest()[:8], "big")
        rng = random.Random(seed)
        return [self.make_case(f"{label}-g{group}-t{target}", rng)
                for group in range(groups) for target in range(targets)]

    def verify_point(self, x: int, a: int, b: int, h: int) -> bool:
        """Full check that an encoded point x equals a*G + b*H (two scalar multiplications)."""
        try:
            point = self.decode(x)
            target = self.decode(h)
        except ValueError:
            return False
        return point == self.add(self.mul_scalar(a % self.N), self.mul_scalar(b % self.N, target))

    def collision_solution(self, a1: int, b1: int, a2: int, b2: int, h: int) -> int | None:
        """Candidate log from two walks reaching one point: (a1 - a2) / (b2 - b1) mod N.

        Returned only if it actually solves encode(x*G) == h; a collision between a genuine
        and a forged point yields None.
        """
        if (b2 - b1) % self.N == 0:
            return None
        candidate = (a1 - a2) * pow(b2 - b1, -1, self.N) % self.N
        try:
            return candidate if self.encode(self.mul_scalar(candidate)) == h else None
        except ValueError:
            return None

    def expected_steps(self) -> float:
        """Expected rho walk steps for a full solve, sqrt(pi * N / 2)."""
        return math.sqrt(math.pi * self.N / 2)


SECP256K1 = Curve(
    "secp256k1", "secp256k1",
    p=0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F,
    a=0,
    b=7,
    n=0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141,
    gx=0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
    gy=0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8,
)

P256 = Curve(
    "p256", "P-256 / secp256r1",
    p=0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF,
    a=-3,
    b=0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B,
    n=0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551,
    gx=0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
    gy=0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5,
)

P384 = Curve(
    "p384", "P-384 / secp384r1",
    p=0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFFFF0000000000000000FFFFFFFF,
    a=-3,
    b=0xB3312FA7E23EE7E4988E056BE3F82D19181D9C6EFE8141120314088F5013875AC656398D8A2ED19D2A85C8EDD3EC2AEF,
    n=0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFC7634D81F4372DDF581A0DB248B0A77AECEC196ACCC52973,
    gx=0xAA87CA22BE8B05378EB1C71EF320AD746E1D3B628BA79B9859F741E082542A385502F25DBF55296C3A545E3872760AB7,
    gy=0x3617DE4A96262C6F5D9E98BF9292DC29F8F41DBD289A147CE9DA3113B5F0B8C00A60B1CE1D7E819D7A431D7C90EA0E5F,
)

CURVES = {curve.key: curve for curve in (SECP256K1, P256, P384)}
# the same NIST curves under their SEC names
ALIASES = {"secp256r1": "p256", "secp384r1": "p384", "nistp256": "p256", "nistp384": "p384"}


def get_curve(name: str) -> Curve:
    key = ALIASES.get(name, name)
    if key not in CURVES:
        raise ValueError(f"unknown curve {name!r}; available: {', '.join(CURVES)}")
    return CURVES[key]
