"""Prime-field (F_p) factor bases and Semaev S_3 decomposition counting.

The F_p counterpart of the binary-field quantities in ``quantities.py``, at toy sizes
(p < 2^17).  Conventions, fixed and documented:

* for a size parameter n the field is F_p with p the smallest prime >= 2^n;
* the curve is the short Weierstrass curve E: y^2 = x^3 + x + 1 over F_p
  (nonsingular for p > 31, which holds throughout the supported range);
* the factor base of dimension k is the classic interval V = {2, ..., 2^k} of
  candidate x-coordinates (the standard prime-field choice, unlike the binary
  track's vector subspaces);
* x in F_p is *liftable* when x^3 + x + 1 is a quadratic residue or zero, i.e. when
  it is the x-coordinate of a point of E.

S_3 is Semaev's summation polynomial for short Weierstrass curves:

    S3(x1, x2, x3) = (x1 - x2)^2 x3^2
                     - 2 ((x1 + x2)(x1 x2 + a) + 2 b) x3
                     + (x1 x2 - a)^2 - 4 b (x1 + x2)          (mod p, a = b = 1)

S3(x1, x2, x3) = 0 exactly when there are points P1, P2, P3 on E with x(P_i) = x_i and
P1 + P2 + P3 = O.  ``decomp2_count`` counts distinct liftable targets x3 decomposable as
P1 + P2 (up to sign) with both x1, x2 liftable elements of V.
"""
from __future__ import annotations

A_COEF = 1
B_COEF = 1
FP_MAX_PAIRS = 1 << 22  # quadratic solves per count; beyond this the Python check refuses


def smallest_prime_at_least(n: int) -> int:
    """The field prime for size parameter n: the smallest prime >= 2^n (deterministic)."""
    if not 4 <= n <= 17:
        raise ValueError("prime-field instances use 4 <= n <= 17")

    def is_prime(m: int) -> bool:
        if m % 2 == 0:
            return m == 2
        r = 3
        while r * r <= m:
            if m % r == 0:
                return False
            r += 2
        return True

    p = 1 << n
    while not is_prime(p):
        p += 1
    return p


def sqrt_mod(value: int, p: int) -> int | None:
    """A square root of value mod p (p odd prime), or None if value is a non-residue."""
    value %= p
    if value == 0:
        return 0
    if pow(value, (p - 1) // 2, p) != 1:
        return None
    if p % 4 == 3:
        return pow(value, (p + 1) // 4, p)
    # Tonelli-Shanks
    q, s = p - 1, 0
    while q % 2 == 0:
        q //= 2
        s += 1
    z = 2
    while pow(z, (p - 1) // 2, p) != p - 1:
        z += 1
    c = pow(z, q, p)
    r = pow(value, (q + 1) // 2, p)
    t = pow(value, q, p)
    m = s
    while t != 1:
        i, t2 = 1, t * t % p
        while t2 != 1:
            t2 = t2 * t2 % p
            i += 1
        b = pow(c, 1 << (m - i - 1), p)
        r, t, c, m = r * b % p, t * b * b % p, b * b % p, i
    return r


def liftable(x: int, p: int) -> bool:
    """Is x the x-coordinate of a point of y^2 = x^3 + x + 1 over F_p?"""
    rhs = (x * x * x + A_COEF * x + B_COEF) % p
    return rhs == 0 or pow(rhs, (p - 1) // 2, p) == 1


def fb_interval(n: int, fb: dict) -> list[int]:
    """The interval factor base {2, ..., 2^k} for size parameter n."""
    from .quantities import resolve_k

    k = resolve_k(fb, n)
    if not 2 <= k <= n:
        raise ValueError(f"interval factor base needs 2 <= k <= n (got k={k} at n={n})")
    return list(range(2, (1 << k) + 1))


def s3(x1: int, x2: int, x3: int, p: int) -> int:
    a, b = A_COEF, B_COEF
    return (((x1 - x2) ** 2 * x3 * x3
             - 2 * ((x1 + x2) * (x1 * x2 + a) + 2 * b) * x3
             + (x1 * x2 - a) ** 2 - 4 * b * (x1 + x2)) % p)


def fb_size(n: int, fb: dict) -> int:
    return len(fb_interval(n, fb))


def decomp2_count(n: int, fb: dict) -> int:
    """Distinct liftable x3 with S3(x1, x2, x3) = 0 for liftable x1, x2 in the interval V."""
    p = smallest_prime_at_least(n)
    elements = [x for x in fb_interval(n, fb) if liftable(x, p)]
    if len(elements) * (len(elements) + 1) // 2 > FP_MAX_PAIRS:
        raise ValueError(f"interval too large to check exhaustively at n={n} "
                         f"({len(elements)} liftable elements)")
    targets: set[int] = set()
    for i, x1 in enumerate(elements):
        for x2 in elements[i:]:
            # S3 as A x3^2 + B x3 + C mod p
            A = (x1 - x2) ** 2 % p
            Bc = (-2 * ((x1 + x2) * (x1 * x2 + A_COEF) + 2 * B_COEF)) % p
            C = ((x1 * x2 - A_COEF) ** 2 - 4 * B_COEF * (x1 + x2)) % p
            if A == 0:
                if Bc != 0:
                    x3 = (-C * pow(Bc, -1, p)) % p
                    if x3 not in targets and liftable(x3, p):
                        targets.add(x3)
                continue
            disc = (Bc * Bc - 4 * A * C) % p
            root = sqrt_mod(disc, p)
            if root is None:
                continue
            inv2a = pow(2 * A, -1, p)
            for num in ((-Bc + root) % p, (-Bc - root) % p):
                x3 = num * inv2a % p
                if x3 not in targets and liftable(x3, p):
                    targets.add(x3)
    return len(targets)


FP_QUANTITIES = {"fb_size": fb_size, "decomp2_count": decomp2_count}
FP_MAX_N = {"fb_size": 16, "decomp2_count": 14}
