"""Real-curve tracks: curve arithmetic, integer encoding, and the EC oracle.

Every registered curve is checked against its defining identities with a raw
double-and-add ladder (no order reduction, so a wrong group order cannot pass).
"""
import math

import pytest
from importlib.resources import files

from dlog_rho.curves import CURVES, get_curve
from dlog_rho.runner import run_generic

ec = CURVES["secp256k1"]  # the oracle tests below run on secp256k1

# Well-known coordinates of 2*G on secp256k1.
DOUBLE_X = 0xC6047F9441ED7D6D3045406E95C07CD85C778E4B8CEF3CA7ABAC09B95C709EE5
DOUBLE_Y = 0x1AE168FEA63DC339A3C58419466CEAEEF7F632653266D0E1236431A950CFE52A


def raw_mul(curve, k, point):
    """Double-and-add with no reduction mod the order."""
    result, addend = None, point
    while k:
        if k & 1:
            result = curve.add(result, addend)
        addend = curve.add(addend, addend)
        k >>= 1
    return result


@pytest.mark.parametrize("key", sorted(CURVES))
def test_curve_identities(key):
    curve = CURVES[key]
    assert curve.on_curve(curve.G)
    assert raw_mul(curve, curve.N, curve.G) is None  # the order is real
    assert curve.mul_scalar(curve.N - 1) == (curve.G[0], curve.P - curve.G[1])
    assert curve.mul_scalar(2) == curve.add(curve.G, curve.G)
    point = curve.mul_scalar(123456789)
    assert curve.on_curve(point) and curve.decode(curve.encode(point)) == point
    assert curve.encode(None) == 0 and curve.decode(0) is None


def test_secp256k1_known_double():
    assert ec.mul_scalar(2) == (DOUBLE_X, DOUBLE_Y)


def test_aliases_resolve():
    assert get_curve("secp256r1") is CURVES["p256"]
    assert get_curve("secp384r1") is CURVES["p384"]
    assert get_curve("nistp256") is CURVES["p256"]
    with pytest.raises(ValueError):
        get_curve("curve1337")


@pytest.mark.parametrize("key", sorted(CURVES))
def test_decode_rejects_non_points(key):
    curve = CURVES[key]
    with pytest.raises(ValueError):
        curve.decode(2 * (curve.P + 1))
    # find an x whose x^3 + a*x + b is a quadratic non-residue, so no y exists
    x = 1
    while pow((x * x * x + curve.A * x + curve.B) % curve.P, (curve.P - 1) // 2, curve.P) == 1:
        x += 1
    with pytest.raises(ValueError):
        curve.decode(2 * x)


@pytest.mark.parametrize("key", sorted(CURVES))
def test_cases_are_deterministic_and_secret_free(key):
    curve = CURVES[key]
    first = curve.make_cases("unit", targets=2)
    assert first == curve.make_cases("unit", targets=2)
    assert len(first) == 2
    for case in first:
        assert "x" not in case and case["kind"] == key
        assert case["q"] == curve.N and case["g"] == curve.encode(curve.G)
        assert isinstance(case["h"], int) and case["h"] != 0


def test_expected_steps_scale_with_order():
    assert math.log2(CURVES["secp256k1"].expected_steps()) == pytest.approx(128.3, abs=0.1)
    assert math.log2(CURVES["p384"].expected_steps()) == pytest.approx(192.3, abs=0.1)


def test_ec_oracle_counts_operations():
    case = {"id": "known", "kind": "secp256k1", "q": ec.N, "g": ec.encode(ec.G),
            "h": ec.encode(ec.mul_scalar(5)), "seed": 1}
    solver = (
        "def solve(G, g, h):\n"
        "    a = G.mul(g, g)\n"   # one point addition: 2*G
        "    b = G.pow(g, 2)\n"   # pow_cost(2) = 1 operation
        "    assert a == b\n"
        "    return 5\n"
    )
    result = run_generic(solver, [case], sandbox=False, timeout=120)
    assert result["all_correct"], result
    assert result["cases"][0]["ops"] == 2


def test_ec_oracle_flags_wrong_answer():
    case = {"id": "wrong", "kind": "secp256k1", "q": ec.N, "g": ec.encode(ec.G),
            "h": ec.encode(ec.mul_scalar(7)), "seed": 1}
    result = run_generic("def solve(G, g, h):\n    return 5\n", [case], sandbox=False, timeout=60)
    assert result["ok"] and not result["all_correct"]


def test_r_adding_walk_steps_on_ec_oracle():
    """The safe-prime walk idiom (mask, partition, table) works unchanged on encoded points."""
    case = {"id": "walk", "kind": "secp256k1", "q": ec.N, "g": ec.encode(ec.G),
            "h": ec.encode(ec.mul_scalar(9)), "seed": 42}
    solver = (
        "def solve(G, g, h):\n"
        "    x = h\n"
        "    for _ in range(4):\n"
        "        x = G.mul(x, g)\n"   # x <- x + G, so x tracks 9*G + 4*G = 13*G
        "    assert x == G.pow(g, 13)\n"
        "    return 9\n"             # the discrete log of h, not the walked multiple
    )
    result = run_generic(solver, [case], sandbox=False, timeout=60)
    assert result["all_correct"], result
    assert result["cases"][0]["ops"] == 4 + 5  # 4 additions + pow_cost(13) = 3 doublings + 2 adds


def test_ec_baseline_walks_fixed_budget_and_reports_telemetry():
    source = files("dlog_rho.solvers").joinpath("ec_baseline.py").read_text()
    source = source.replace("STEP_TARGET = 20000", "STEP_TARGET = 1500")
    cases = ec.make_cases("bench-unit", targets=1)
    result = run_generic(source, cases, sandbox=False, timeout=300)
    assert result["ok"], result
    assert not result["all_correct"]  # a 256-bit solve is never the metric
    case = result["cases"][0]
    steps, dps = int(case["answer"]) >> 32, int(case["answer"]) & 0xFFFFFFFF
    assert steps == 1500
    assert dps > 0
    assert case["ops"] >= steps  # every walk step is at least one oracle operation


def test_ec_baseline_passes_policy():
    from dlog_rho.policy import check_generic_source
    assert not check_generic_source(files("dlog_rho.solvers").joinpath("ec_baseline.py").read_text())


def test_collision_solution_unit():
    """The collision algebra on known scalars: two representations of 6*G give the log of 5*G."""
    h = ec.encode(ec.mul_scalar(5))
    # 1*G + 1*H = 6*G and 6*G + 0*H = 6*G
    assert ec.collision_solution(1, 1, 6, 0, h) == 5
    assert ec.collision_solution(6, 0, 1, 1, h) == 5
    # b difference zero: useless collision
    assert ec.collision_solution(1, 1, 2, 1, h) is None
    # a "collision" between inconsistent points never yields a solution
    assert ec.collision_solution(1, 1, 2, 0, h) is None


def test_verify_point_unit():
    h = ec.encode(ec.mul_scalar(5))
    x = ec.encode(ec.mul_scalar(6))
    assert ec.verify_point(x, 1, 1, h)
    assert ec.verify_point(x, 6, 0, h)
    assert not ec.verify_point(x, 2, 1, h)
    assert not ec.verify_point(2 * 3, 1, 1, h)  # invalid encoding


def test_compare_generic_ec_metrics():
    from dlog_rho.runner import compare_generic

    source = files("dlog_rho.solvers").joinpath("ec_baseline.py").read_text()
    source = source.replace("STEP_TARGET = 20000", "STEP_TARGET = 800")
    cases = ec.make_cases("cmp-unit", targets=2)
    metrics, raw = compare_generic(source, source, cases, sandbox=False, timeout=300)
    assert raw["ok"], raw
    assert metrics["suite_id"] == "rho-ec-secp256k1"
    assert len(metrics["cases"]) == 2
    for row in metrics["cases"]:
        assert row["parent_steps"] == row["candidate_steps"] == 800
        assert row["parent_dps"] == row["candidate_dps"] > 0
    # identical solvers: ratio 1 and the CI straddles it
    assert metrics["ops_ratio"] == 1.0
    low, high = metrics["ops_ratio_ci95"]
    assert low <= 1.0 <= high
    # a solver that returns no telemetry is an error, not a comparison
    bad, err = compare_generic(source, "def solve(G, g, h):\n    return 5\n", cases, sandbox=False, timeout=60)
    assert bad == {} and "telemetry" in err["error"]
