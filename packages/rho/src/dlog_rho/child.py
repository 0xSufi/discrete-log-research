"""Sandboxed evaluator for rho-v1 candidates (run as a separate process / Docker container).

The candidate implements ``solve(G, g, h) -> int`` where ``G`` is a *counting generic-group
oracle* for the order-``q`` subgroup of ``Z_p^*``:

* ``G.order``  – the prime group order ``q``;  ``G.identity`` – ``1``;  ``G.seed`` – a per-case seed;
* ``G.mul(a, b)``, ``G.sqr(a)`` – one group operation each;
* ``G.pow(a, e)`` – charged as square-and-multiply: ``bitlen(e) - 1`` squarings + ``popcount(e) - 1``
  multiplications (``e`` reduced mod ``q``);
* ``G.inv(a)`` – charged as ``pow(a, q - 1)``;
* ``G.ops()`` – operations used so far.

Elements are integers, so candidates may hash/compare/partition them freely.  The modulus ``p`` is
not exposed.  Cases whose ``kind`` names a registered curve (``secp256k1``, ``p256``, ``p384``)
use an elliptic-curve oracle instead (elements are encoded points, ``mul`` is a point addition,
``inv`` a negation); correctness there is ``encode(answer * G) == h``.  The child reports
per-case operation counts, wall time and correctness.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import resource
import sys
import time
from pathlib import Path


def pow_cost(e: int) -> int:
    if e <= 1:
        return 0
    return e.bit_length() - 1 + bin(e).count("1") - 1


def load_curves():
    """Load the mounted sibling curves.py (also works inside the Docker sandbox)."""
    spec = importlib.util.spec_from_file_location("curves_ref", Path(__file__).with_name("curves.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_ec_group(seed: int, curve):
    """Counting generic-group oracle for a registered curve; elements are encoded point integers."""
    counter = [0]

    def mul(a: int, b: int) -> int:
        counter[0] += 1
        return curve.encode(curve.add(curve.decode(a), curve.decode(b)))

    def sqr(a: int) -> int:
        counter[0] += 1
        point = curve.decode(a)
        return curve.encode(curve.add(point, point))

    def gpow(a: int, e: int) -> int:
        e %= curve.N
        counter[0] += pow_cost(e)
        return curve.encode(curve.mul_scalar(e, curve.decode(a)))

    def inv(a: int) -> int:
        counter[0] += 1  # negation is cheap on a curve; unlike Z_p* it is not a pow
        point = curve.decode(a)
        return curve.encode(None if point is None else (point[0], -point[1] % curve.P))

    def ops() -> int:
        return counter[0]

    class Group:
        __slots__ = ()
        order = curve.N
        identity = 0

    group = Group()
    Group.mul = staticmethod(mul)
    Group.sqr = staticmethod(sqr)
    Group.pow = staticmethod(gpow)
    Group.inv = staticmethod(inv)
    Group.ops = staticmethod(ops)
    Group.seed = seed
    return group, counter


def make_group(p: int, q: int, seed: int):
    counter = [0]

    def mul(a: int, b: int) -> int:
        counter[0] += 1
        return a * b % p

    def sqr(a: int) -> int:
        counter[0] += 1
        return a * a % p

    def gpow(a: int, e: int) -> int:
        e %= q
        counter[0] += pow_cost(e)
        return pow(a, e, p)

    def inv(a: int) -> int:
        counter[0] += pow_cost(q - 1)
        return pow(a, q - 1, p)

    def ops() -> int:
        return counter[0]

    class Group:
        __slots__ = ()
        order = q
        identity = 1

    group = Group()
    # attach methods as plain attributes of the class namespace (no access to p via attributes)
    Group.mul = staticmethod(mul)
    Group.sqr = staticmethod(sqr)
    Group.pow = staticmethod(gpow)
    Group.inv = staticmethod(inv)
    Group.ops = staticmethod(ops)
    Group.seed = seed
    return group, counter


class LimitedOutput(io.TextIOBase):
    def __init__(self, limit: int = 16384):
        self.remaining = limit

    def write(self, text: str) -> int:
        self.remaining -= len(text)
        if self.remaining < 0:
            raise RuntimeError("solver output limit exceeded")
        return len(text)


def emit(payload: dict) -> None:
    sys.__stdout__.write(json.dumps(payload, separators=(",", ":")) + "\n")


def main() -> None:
    solver_path, cases_path, memory_text, cpu_text = sys.argv[1:5]
    memory_bytes = max(64, min(int(memory_text), 4096)) * 1024 * 1024
    cpu_seconds = max(1, min(int(cpu_text), 3600))
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024 * 1024, 1024 * 1024))
    cases = json.loads(Path(cases_path).read_text())
    if not isinstance(cases, list) or not 1 <= len(cases) <= 256:
        raise ValueError("invalid case list")
    output = LimitedOutput()
    details = []
    curves = None
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        spec = importlib.util.spec_from_file_location("candidate_solver", solver_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        solve = getattr(module, "solve")
        for case in cases:
            g, h = int(case["g"]), int(case["h"])
            kind = case.get("kind", "safe-prime")
            if kind != "safe-prime":
                if curves is None:
                    curves = load_curves()
                curve = curves.CURVES[kind]
                q = curve.N
                group, counter = make_ec_group(int(case["seed"]), curve)
                started = time.perf_counter()
                answer = solve(group, g, h)
                elapsed = time.perf_counter() - started
                correct = (isinstance(answer, int) and not isinstance(answer, bool)
                           and curve.encode(curve.mul_scalar(answer % q)) == h)
                details.append({"id": case["id"], "correct": correct, "ops": counter[0],
                                "ms": round(elapsed * 1000, 3),
                                # EC solvers can never be correct; they return walk telemetry
                                # (e.g. (steps << 32) | distinguished_points) as the answer.
                                "answer": str(answer) if isinstance(answer, int) and answer.bit_length() < 4096 else None})
                continue
            p, q = int(case["p"]), int(case["q"])
            group, counter = make_group(p, q, int(case["seed"]))
            started = time.perf_counter()
            answer = solve(group, g, h)
            elapsed = time.perf_counter() - started
            correct = (isinstance(answer, int) and not isinstance(answer, bool)
                       and pow(g, answer % q, p) == h)
            details.append({"id": case["id"], "correct": correct, "ops": counter[0],
                            "ms": round(elapsed * 1000, 3)})
    correct = sum(item["correct"] for item in details)
    emit({"ok": True, "correct": correct, "total": len(details), "all_correct": correct == len(details),
          "cases": details})


if __name__ == "__main__":
    try:
        main()
    except BaseException as error:  # noqa: BLE001 - report every failure to the parent
        emit({"ok": False, "error": f"{type(error).__name__}: {error}"[:2000]})
        sys.exit(2)
