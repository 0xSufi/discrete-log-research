"""secp256k1 group arithmetic for the real-parameter rho track.

Pure-Python affine point arithmetic over y^2 = x^3 + 7 mod P, stdlib only, so the
sandboxed evaluator can mount this file next to ``child.py`` inside the container.

Points are encoded as integers ``2*x + (y & 1)`` (the point at infinity encodes as 0),
which makes the encoding injective on affine points and lets generic-group solvers
hash, mask and partition elements exactly as in the safe-prime track.

Challenges are self-generated: a case stores ``h = x*G`` for a random ``x`` that is
never recorded.  Solving one is a ~2^128.3-operation task; the track measures
*algorithmic* improvements (walk structure, ops per step), never proximity to a break.
"""
from __future__ import annotations

import hashlib
import math
import random

P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
G = (
    0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
    0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8,
)

# Affine points are (x, y) tuples; None is the point at infinity.
Point = tuple[int, int] | None


def add(a: Point, b: Point) -> Point:
    if a is None:
        return b
    if b is None:
        return a
    x1, y1 = a
    x2, y2 = b
    if x1 == x2:
        if (y1 + y2) % P == 0:
            return None
        lam = 3 * x1 * x1 * pow(2 * y1, -1, P) % P
    else:
        lam = (y2 - y1) * pow(x2 - x1, -1, P) % P
    x3 = (lam * lam - x1 - x2) % P
    return x3, (lam * (x1 - x3) - y1) % P


def mul_scalar(k: int, point: Point = G) -> Point:
    k %= N
    result = None
    addend = point
    while k:
        if k & 1:
            result = add(result, addend)
        addend = add(addend, addend)
        k >>= 1
    return result


def encode(point: Point) -> int:
    if point is None:
        return 0
    x, y = point
    return 2 * x + (y & 1)


def decode(value: int) -> Point:
    if value == 0:
        return None
    x, parity = divmod(value, 2)
    if not 0 < x < P:
        raise ValueError("invalid point encoding")
    rhs = (x * x * x + 7) % P
    y = pow(rhs, (P + 1) // 4, P)
    if y * y % P != rhs:
        raise ValueError("encoding is not a curve point")
    if y & 1 != parity:
        y = P - y
    return x, y


def make_cases(label: str, *, groups: int = 1, targets: int = 4) -> list[dict]:
    """Deterministic self-generated challenges; the exponent is never stored."""
    seed = int.from_bytes(hashlib.sha256(f"rho-ec:{label}".encode()).digest()[:8], "big")
    rng = random.Random(seed)
    cases = []
    for group in range(groups):
        for target in range(targets):
            x = rng.randrange(1, N)
            cases.append({"id": f"{label}-g{group}-t{target}", "kind": "secp256k1", "q": N,
                          "g": encode(G), "h": encode(mul_scalar(x)), "seed": rng.getrandbits(48)})
    return cases


def expected_steps() -> float:
    """Expected rho walk steps for a full solve, sqrt(pi * N / 2) ~ 2^128.3."""
    return math.sqrt(math.pi * N / 2)
