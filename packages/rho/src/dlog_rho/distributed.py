"""Distributed distinguished-point walks for large rho-v1 tasks (48-64-bit groups).

All workers use the same r-adding iteration function, derived from the task's ``walk_seed``,
so distinguished points submitted by different contributors can collide on the coordinator.
Workers use direct modular arithmetic here (speed matters); correctness of a collision is
re-checked by the coordinator with ``pow(g, x, p) == h``.

Tasks whose ``kind`` names a registered curve (secp256k1, p256, p384) walk the curve instead:
the table holds encoded points ``a*G + b*H``, one point addition per step, and the coordinator
re-checks a collision with ``encode(x*G) == h``.
"""
from __future__ import annotations

import random
import secrets
import time


def step_table(task: dict) -> tuple[list[int], list[int], list[int]]:
    p, q, g, h = (int(task[k]) for k in ("p", "q", "g", "h"))
    rng = random.Random(int(task["walk_seed"]))
    r = int(task["r"])
    steps_a = [rng.randrange(q) for _ in range(r)]
    steps_b = [rng.randrange(q) for _ in range(r)]
    table = [pow(g, a, p) * pow(h, b, p) % p for a, b in zip(steps_a, steps_b)]
    return steps_a, steps_b, table


def run_walks(task: dict, *, seconds: float = 20.0, max_points: int = 4000) -> tuple[list[list[str]], int]:
    """Walk from random starts until ``seconds`` elapse; return distinguished points and steps."""
    p, q, g, h = (int(task[k]) for k in ("p", "q", "g", "h"))
    r, theta_bits = int(task["r"]), int(task["theta_bits"])
    steps_a, steps_b, table = step_table(task)
    mask = (1 << theta_bits) - 1
    max_len = 20 << theta_bits
    rng = random.Random(secrets.randbits(64))
    points: list[list[str]] = []
    steps = 0
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and len(points) < max_points:
        a = rng.randrange(q)
        b = rng.randrange(q)
        x = pow(g, a, p) * pow(h, b, p) % p
        for _ in range(max_len):
            if x & mask == 0:
                points.append([str(x), str(a % q), str(b % q)])
                break
            j = x % r
            x = x * table[j] % p
            a += steps_a[j]
            b += steps_b[j]
            steps += 1
    return points, steps


def ec_step_table(task: dict) -> tuple[list[int], list[int], list[int]]:
    """The shared r-adding table of a curve task; entries are encoded points a*G + b*H."""
    from .curves import get_curve

    curve = get_curve(task["kind"])
    q, h = int(task["q"]), int(task["h"])
    rng = random.Random(int(task["walk_seed"]))
    r = int(task["r"])
    steps_a = [rng.randrange(q) for _ in range(r)]
    steps_b = [rng.randrange(q) for _ in range(r)]
    target = curve.decode(h)
    table = [curve.encode(curve.add(curve.mul_scalar(a), curve.mul_scalar(b, target)))
             for a, b in zip(steps_a, steps_b)]
    return steps_a, steps_b, table


def run_walks_ec(task: dict, *, seconds: float = 20.0, max_points: int = 4000) -> tuple[list[list[str]], int]:
    """EC variant of run_walks: same walk, one point addition per step on encoded points."""
    from .curves import get_curve

    curve = get_curve(task["kind"])
    q, h = int(task["q"]), int(task["h"])
    r, theta_bits = int(task["r"]), int(task["theta_bits"])
    steps_a, steps_b, table = ec_step_table(task)
    target = curve.decode(h)
    decoded_table = [curve.decode(entry) for entry in table]
    mask = (1 << theta_bits) - 1
    max_len = 20 << theta_bits
    rng = random.Random(secrets.randbits(64))
    points: list[list[str]] = []
    steps = 0
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and len(points) < max_points:
        a = rng.randrange(q)
        b = rng.randrange(q)
        point = curve.add(curve.mul_scalar(a), curve.mul_scalar(b, target))
        x = curve.encode(point)
        for _ in range(max_len):
            if x & mask == 0:
                points.append([str(x), str(a % q), str(b % q)])
                break
            j = x % r
            point = curve.add(point, decoded_table[j])
            x = curve.encode(point)
            a += steps_a[j]
            b += steps_b[j]
            steps += 1
    return points, steps
