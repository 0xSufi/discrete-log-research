from __future__ import annotations

import random
import time
from dataclasses import dataclass

from .boolean import make_note7_system
from .elliptic import BinaryCurve
from .fields import GF2Extension
from .macaulay import verify_lifted_assignment
from .plugins import Strategy

NOTE7_MODULUS = (1 << 12) | (1 << 3) | 1


@dataclass
class Note7Experiment:
    seed: int = 150401175
    attempts: int = 32
    degree: int = 4
    strategy: Strategy | None = None

    def run(self) -> dict:
        started = time.perf_counter()
        strategy = self.strategy or Strategy(degree=self.degree)
        field = GF2Extension(NOTE7_MODULUS)
        curve = BinaryCurve(field, 1, 1)
        rng = random.Random(self.seed)
        points = curve.points[1:]
        attempts = []
        for attempt in range(self.attempts):
            first = points[rng.randrange(len(points))]
            second = points[rng.randrange(len(points))]
            u = 1 + rng.randrange(1000)
            v = 1 + rng.randrange(1000)
            target = curve.add(curve.scalar_multiply(u, first), curve.scalar_multiply(v, second))
            if target.is_infinity:
                attempts.append({"attempt": attempt, "status": "infinite-target"})
                continue
            system = make_note7_system(field, curve.b, target.x)
            result = strategy.run(system)
            record = {
                "attempt": attempt,
                "target": {"x": target.x, "y": target.y, "u": u, "v": v, "P": first.x, "Q": second.x},
                "system": system.metadata(),
                "strategy": result.metadata(),
            }
            if result.nonlinear.assignment is None:
                record["status"] = "unsatisfiable"
                attempts.append(record)
                continue
            assignment = result.nonlinear.assignment
            decoded = system.decode(assignment)
            coordinate_valid = system.verify(assignment)
            direct_s3 = {
                "first": curve.s3(decoded["u1"], decoded["x1"], decoded["x2"]),
                "second": curve.s3(decoded["u1"], decoded["x3"], target.x),
            }
            macaulay_check = verify_lifted_assignment(result.matrix, result.elimination, assignment)
            certificate = curve.certify_chained_relation(
                [decoded["x1"], decoded["x2"], decoded["x3"]], decoded["u1"], target
            )
            record.update(
                {
                    "status": "certified-relation" if certificate.valid else "certificate-failed",
                    "assignment": assignment,
                    "decoded": decoded,
                    "coordinate_valid": coordinate_valid,
                    "direct_s3": direct_s3,
                    "macaulay_certificate": macaulay_check,
                    "curve_certificate": certificate.as_dict(),
                }
            )
            attempts.append(record)
            if certificate.valid and coordinate_valid and macaulay_check["valid"] and not any(direct_s3.values()):
                return {
                    "status": "certified-relation",
                    "scope": "chained-S3 relation only; no discrete logarithm recovered",
                    "parameters": {
                        "n": 12,
                        "m": 3,
                        "t": 3,
                        "k": 4,
                        "field_modulus": NOTE7_MODULUS,
                        "curve_a": curve.a,
                        "curve_b": curve.b,
                        "seed": self.seed,
                    },
                    "attempt": record,
                    "attempts_before_success": attempt + 1,
                    "resources": {"elapsed_seconds": time.perf_counter() - started},
                }
        return {
            "status": "exhausted",
            "scope": "no certified relation found within the bounded attempts",
            "attempts": attempts,
            "resources": {"elapsed_seconds": time.perf_counter() - started},
        }
