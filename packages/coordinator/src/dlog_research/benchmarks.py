"""Fixed, serializable discrete-log benchmark cases.

Cases deliberately exclude the sampled exponent. An answer is checked by the
modular equation, so any congruent discrete logarithm is accepted.
"""

from __future__ import annotations

import hashlib
from typing import Iterable

from dlog_common.primes import is_probable_prime

SUITE_ID = "safe-prime-v1"
DEFAULT_BITS = (16, 20, 24)
DEFAULT_CASES_PER_SIZE = 2


def find_safe_prime(bits: int, variant: int = 0) -> int:
    if not 8 <= bits <= 63:
        raise ValueError("benchmark sizes must be between 8 and 63 bits")
    start = (1 << (bits - 1)) + variant * 8
    candidate = start + ((3 - start) % 4)
    limit = 1 << bits
    while candidate < limit:
        if is_probable_prime((candidate - 1) // 2) and is_probable_prime(candidate):
            return candidate
        candidate += 4
    raise ValueError(f"no safe prime found for {bits=}, {variant=}")


def subgroup_generator(prime: int) -> int:
    order = (prime - 1) // 2
    for base in range(2, 100):
        generator = pow(base, 2, prime)
        if generator != 1 and pow(generator, order, prime) == 1:
            return generator
    raise ValueError(f"no subgroup generator found for {prime}")


def _exponent(suite_seed: str, bits: int, index: int, order: int) -> int:
    digest = hashlib.sha256(f"{suite_seed}:{bits}:{index}".encode()).digest()
    return 1 + int.from_bytes(digest, "big") % (order - 1)


def make_cases(
    suite_seed: str,
    bits: Iterable[int] = DEFAULT_BITS,
    cases_per_size: int = DEFAULT_CASES_PER_SIZE,
) -> list[dict[str, int | str]]:
    if not suite_seed or len(suite_seed) > 128:
        raise ValueError("suite_seed must contain 1 to 128 characters")
    if not 1 <= cases_per_size <= 20:
        raise ValueError("cases_per_size must be between 1 and 20")
    cases: list[dict[str, int | str]] = []
    for bit_count in bits:
        group_digest = hashlib.sha256(f"group:{suite_seed}:{bit_count}".encode()).digest()
        variant_limit = max(1, min(1024, (1 << (bit_count - 2)) // 8))
        variant = int.from_bytes(group_digest[:2], "big") % variant_limit
        prime = find_safe_prime(bit_count, variant)
        generator = subgroup_generator(prime)
        order = (prime - 1) // 2
        for index in range(cases_per_size):
            exponent = _exponent(suite_seed, bit_count, index, order)
            cases.append(
                {
                    "id": f"{bit_count}-{index}",
                    "bits": bit_count,
                    "p": prime,
                    "g": generator,
                    "h": pow(generator, exponent, prime),
                }
            )
    return cases


def public_cases() -> list[dict[str, int | str]]:
    return make_cases("public-v1")


def check_answer(case: dict[str, int | str], answer: object) -> bool:
    if isinstance(answer, bool) or not isinstance(answer, int):
        return False
    prime = int(case["p"])
    return 0 <= answer < prime - 1 and pow(int(case["g"]), answer, prime) == int(case["h"])
