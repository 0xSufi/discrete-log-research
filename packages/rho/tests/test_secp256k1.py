"""secp256k1 real-parameter track: curve arithmetic, integer encoding, and the EC oracle."""
from dlog_rho import secp256k1 as ec
from dlog_rho.runner import run_generic

# Well-known coordinates of 2*G on secp256k1.
DOUBLE_X = 0xC6047F9441ED7D6D3045406E95C07CD85C778E4B8CEF3CA7ABAC09B95C709EE5
DOUBLE_Y = 0x1AE168FEA63DC339A3C58419466CEAEEF7F632653266D0E1236431A950CFE52A


def test_generator_double_and_order():
    assert ec.mul_scalar(1) == ec.G
    double = ec.add(ec.G, ec.G)
    assert double == ec.mul_scalar(2) == (DOUBLE_X, DOUBLE_Y)
    assert ec.mul_scalar(3) == ec.add(ec.G, double)
    assert ec.mul_scalar(ec.N) is None
    assert ec.mul_scalar(ec.N - 1) == (ec.G[0], ec.P - ec.G[1])


def test_encode_decode_roundtrip():
    point = ec.mul_scalar(123456789)
    assert ec.decode(ec.encode(point)) == point
    assert ec.encode(None) == 0 and ec.decode(0) is None
    negation = (point[0], ec.P - point[1])
    assert ec.encode(negation) == ec.encode(point) ^ 1
    assert ec.decode(ec.encode(negation)) == negation


def test_decode_rejects_non_points():
    import pytest
    with pytest.raises(ValueError):
        ec.decode(2 * (ec.P + 1))
    # find an x whose x^3 + 7 is a quadratic non-residue, so no y exists
    x = 1
    while pow((x * x * x + 7) % ec.P, (ec.P - 1) // 2, ec.P) == 1:
        x += 1
    with pytest.raises(ValueError):
        ec.decode(2 * x)


def test_ec_cases_are_deterministic_and_secret_free():
    first = ec.make_cases("unit", targets=2)
    assert first == ec.make_cases("unit", targets=2)
    assert len(first) == 2
    for case in first:
        assert "x" not in case and case["kind"] == "secp256k1"
        assert case["q"] == ec.N and case["g"] == ec.encode(ec.G)
        assert isinstance(case["h"], int) and case["h"] != 0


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
    from importlib.resources import files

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
    from importlib.resources import files

    from dlog_rho.policy import check_generic_source
    assert not check_generic_source(files("dlog_rho.solvers").joinpath("ec_baseline.py").read_text())
