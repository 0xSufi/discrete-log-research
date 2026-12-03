"""Primality testing for the group sizes used by the project (up to 96-bit safe primes)."""
from __future__ import annotations

import random

_SMALL = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41)
# Miller-Rabin with the first 13 primes as bases is deterministic for n < 3.3e24 (about 2^81).
_DETERMINISTIC_LIMIT = 3_317_044_064_679_887_385_961_981
_EXTRA_ROUNDS = 24  # above the limit: error probability below 4^-24 per call


def _strong_probable_prime(value: int, base: int, odd: int, power: int) -> bool:
    witness = pow(base, odd, value)
    if witness in (1, value - 1):
        return True
    for _ in range(power - 1):
        witness = witness * witness % value
        if witness == value - 1:
            return True
    return False


def is_probable_prime(value: int) -> bool:
    """Deterministic below ~2^81, probabilistic (error < 2^-48) above; reproducible across runs."""
    if value < 2:
        return False
    for prime in _SMALL:
        if value % prime == 0:
            return value == prime
    odd, power = value - 1, 0
    while odd % 2 == 0:
        power += 1
        odd //= 2
    if not all(_strong_probable_prime(value, base, odd, power) for base in _SMALL):
        return False
    if value < _DETERMINISTIC_LIMIT:
        return True
    rng = random.Random(value)  # seeded by the number itself, so every machine agrees
    return all(_strong_probable_prime(value, rng.randrange(2, value - 1), odd, power) for _ in range(_EXTRA_ROUNDS))
