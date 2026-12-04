"""The prime-field (F_p) layer: S3 identities, Python/Lean agreement, schema and falsification."""
import pytest

from conftest import HAVE_LEAN
from dlog_discovery.falsify import falsify
from dlog_discovery.pipeline import run_conjecture
from dlog_discovery.primefield import (decomp2_count, fb_size, liftable, s3, smallest_prime_at_least)
from dlog_discovery.schema import ConjectureError, validate


def test_s3_vanishes_on_true_sums():
    """S3(x(P), x(Q), x(P+Q)) = 0 against reference curve arithmetic over F_p."""
    import random

    p = smallest_prime_at_least(8)

    def ec_add(P, Q):
        if P is None:
            return Q
        if Q is None:
            return P
        (x1, y1), (x2, y2) = P, Q
        if x1 == x2 and (y1 + y2) % p == 0:
            return None
        if P == Q:
            lam = (3 * x1 * x1 + 1) * pow(2 * y1, -1, p) % p
        else:
            lam = (y2 - y1) * pow(x2 - x1, -1, p) % p
        x3 = (lam * lam - x1 - x2) % p
        return (x3, (lam * (x1 - x3) - y1) % p)

    points = [(x, y) for x in range(p) for y in range(p) if y * y % p == (x * x * x + x + 1) % p]
    rng = random.Random(0)
    checked = 0
    for _ in range(60):
        P, Q = rng.choice(points), rng.choice(points)
        R = ec_add(P, Q)
        if R is not None:
            assert s3(P[0], Q[0], R[0], p) == 0
            checked += 1
    assert checked >= 40


def test_known_values():
    assert smallest_prime_at_least(8) == 257
    assert fb_size(8, {"kind": "interval", "k": 4}) == 15
    assert decomp2_count(8, {"kind": "interval", "k": 4}) == 71
    assert decomp2_count(9, {"kind": "interval", "k": 4}) == 67
    assert decomp2_count(10, {"kind": "interval", "k": 5}) == 153
    assert liftable(2, 257)
    # some x is a non-residue; the Euler-criterion check must agree with a direct square search
    non = next(x for x in range(2, 200) if not liftable(x, 257))
    assert not any(y * y % 257 == (non ** 3 + non + 1) % 257 for y in range(257))


def test_schema_field_rules():
    fp = validate({"quantity": "decomp2_count", "field": "Fp",
                   "factor_base": {"kind": "interval", "k": 4}, "relation": "<=",
                   "rhs": {"expr": "pow2(k)"}, "n_range": [8, 9]})
    assert fp["field"] == "Fp" and fp["factor_base"]["kind"] == "interval"
    # default stays binary
    binary = validate({"quantity": "decomp2_count", "factor_base": {"kind": "lowdeg", "k": 3},
                       "relation": "<=", "rhs": {"expr": "pow2(k)"}, "n_range": [8, 9]})
    assert binary["field"] == "F2n"
    with pytest.raises(ConjectureError):
        validate({"quantity": "decomp3_count", "field": "Fp", "factor_base": {"kind": "interval", "k": 4},
                  "relation": "<=", "rhs": {"expr": "8"}, "n_range": [8, 8]})
    with pytest.raises(ConjectureError):
        validate({"quantity": "fb_size", "field": "Fp", "factor_base": {"kind": "lowdeg", "k": 4},
                  "relation": "<=", "rhs": {"expr": "8"}, "n_range": [8, 8]})
    with pytest.raises(ConjectureError):
        validate({"quantity": "fb_size", "factor_base": {"kind": "interval", "k": 4},
                  "relation": "<=", "rhs": {"expr": "8"}, "n_range": [8, 8]})


def test_falsify_fp():
    conj = validate({"quantity": "decomp2_count", "field": "Fp",
                     "factor_base": {"kind": "interval", "k": 4}, "relation": "==",
                     "rhs": {"expr": "16"}, "n_range": [8, 8]})
    result = falsify(conj, budget_seconds=60)
    assert result["status"] == "falsified"
    assert result["counterexample"]["lhs"] == 71 and result["counterexample"]["rhs"] == 16
    survived = falsify(validate({"quantity": "fb_size", "field": "Fp",
                                 "factor_base": {"kind": "interval", "k": 4}, "relation": "==",
                                 "rhs": {"expr": "pow2(k) - 1"}, "n_range": [8, 10]}), budget_seconds=60)
    assert survived["status"] == "survived" and survived["complete"]


def test_falsified_fp_conjecture_is_rechecked_by_coordinator(app_client):
    from conftest import register

    headers = register(app_client, "alice", "w1")
    record = run_conjecture({"quantity": "decomp2_count", "field": "Fp",
                             "factor_base": {"kind": "interval", "k": 4}, "relation": "==",
                             "rhs": {"expr": "16"}, "n_range": [8, 8]}, None)
    assert record["status"] == "falsified"
    response = app_client.post("/api/conjectures", json={**record, "model": "test"}, headers=headers)
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "falsified" and response.json()["points"] > 0
    detail = app_client.get(f"/api/conjectures/{response.json()['id']}").json()
    assert detail["spec"]["field"] == "Fp"
    assert "mathbb{F}_p" in (detail["statement_latex"] or "")


@pytest.mark.skipif(not HAVE_LEAN, reason="Lean toolchain / built lean/ project not available")
def test_fp_conjecture_proved_in_lean():
    record = run_conjecture({"quantity": "fb_size", "field": "Fp",
                             "factor_base": {"kind": "interval", "k": 4}, "relation": "==",
                             "rhs": {"expr": "pow2(k) - 1"}, "n_range": [8, 10]}, None)
    assert record["status"] == "proved"
    assert record["lean_statement"] and "fpFbSize" in record["lean_statement"]
    assert all(a in {"propext", "Classical.choice", "Quot.sound"} or "native_decide" in a
               for a in record["axioms"])
