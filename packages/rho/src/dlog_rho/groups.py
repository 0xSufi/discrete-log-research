"""Safe-prime subgroup instances for the rho-v1 suite (40-64 bit groups).

A case is ``{"id", "bits", "p", "q", "g", "h", "seed"}`` where ``q = (p - 1) / 2`` is prime and
``g`` generates the order-``q`` subgroup of quadratic residues.  The discrete logarithm of ``h``
is never stored in a case; answers are checked with ``pow(g, x, p) == h``.
"""
from __future__ import annotations

import hashlib
import random
import secrets

from dlog_common.primes import is_probable_prime

# Local evaluation sizes (a single solve must finish in seconds in Python) and the sizes offered
# as distributed distinguished-point tasks for contributor networks.
EVAL_BITS = 40
DISTRIBUTED_BITS = (48, 56, 64)


def random_safe_prime(bits: int, rng: random.Random) -> int:
    if not 16 <= bits <= 96:
        raise ValueError("rho-v1 groups use 16..96-bit safe primes")
    while True:
        q = rng.getrandbits(bits - 1) | (1 << (bits - 2)) | 1
        if q % 3 != 2:  # p = 2q + 1 divisible by 3 when q ≡ 1 (mod 3)
            continue
        if is_probable_prime(q) and is_probable_prime(2 * q + 1):
            return 2 * q + 1


def subgroup_generator(p: int, rng: random.Random) -> int:
    while True:
        base = rng.randrange(2, p - 1)
        g = base * base % p
        if g != 1:
            return g  # every non-identity square generates the prime-order subgroup


def make_case(case_id: str, bits: int, rng: random.Random) -> dict:
    p = random_safe_prime(bits, rng)
    q = (p - 1) // 2
    g = subgroup_generator(p, rng)
    x = rng.randrange(1, q)
    return {"id": case_id, "bits": bits, "p": p, "q": q, "g": g, "h": pow(g, x, p),
            "seed": rng.getrandbits(48)}


def make_cases(label: str, *, bits: int = EVAL_BITS, groups: int = 3, targets: int = 4) -> list[dict]:
    """Deterministic cases for ``label`` (public suite) — fresh labels give hidden suites."""
    seed = int.from_bytes(hashlib.sha256(f"rho-v1:{label}".encode()).digest()[:8], "big")
    rng = random.Random(seed)
    cases = []
    for group in range(groups):
        p = random_safe_prime(bits, rng)
        q = (p - 1) // 2
        g = subgroup_generator(p, rng)
        for target in range(targets):
            x = rng.randrange(1, q)
            cases.append({"id": f"{label}-g{group}-t{target}", "bits": bits, "p": p, "q": q, "g": g,
                          "h": pow(g, x, p), "seed": rng.getrandbits(48)})
    return cases


def public_cases() -> list[dict]:
    return make_cases("public", groups=2, targets=8)


def hidden_cases() -> list[dict]:
    return make_cases("private-" + secrets.token_hex(16), groups=4, targets=12)
