"""The BSGS baselines must size their baby-step table by the subgroup order q = (p-1)/2."""
import sys
from importlib.resources import files
from math import isqrt

import pytest

from dlog_research.benchmarks import make_cases, subgroup_generator


def _load(package, name):
    namespace = {}
    exec(files(package).joinpath(name).read_text(), namespace)
    return namespace["solve"]


SOLVERS = [("dlog_research", "default_solver.py"), ("dlog_worker", "reference_solver.py")]


def _table_size(solve, p, g, h):
    captured = {}

    def profiler(frame, event, arg):
        if event == "return" and frame.f_code is solve.__code__:
            captured.update(frame.f_locals)

    sys.setprofile(profiler)
    try:
        answer = solve(p, g, h)
    finally:
        sys.setprofile(None)
    return answer, captured["m"], len(captured["table"])


@pytest.mark.parametrize("package,name", SOLVERS)
def test_table_sized_by_subgroup_order(package, name):
    solve = _load(package, name)
    for case in make_cases("bsgs-fix", bits=(20, 24), cases_per_size=3):
        p, g, h = int(case["p"]), int(case["g"]), int(case["h"])
        answer, m, size = _table_size(solve, p, g, h)
        q = (p - 1) // 2
        assert pow(g, answer, p) == h
        assert m == isqrt(q) + 1
        assert m < isqrt(p - 1)  # strictly smaller than the old p-sized table
        assert size <= m


@pytest.mark.parametrize("package,name", SOLVERS)
def test_extreme_exponents_still_solved(package, name):
    solve = _load(package, name)
    p = 2 * 1000151 + 1  # safe prime: q = 1000151 is prime
    q = (p - 1) // 2
    g = subgroup_generator(p)
    for x in (0, 1, q - 1, q - 2, q // 2):
        h = pow(g, x, p)
        assert pow(g, solve(p, g, h), p) == h


def test_generic_bsgs_counts_order_q():
    from dlog_rho.groups import make_cases as rho_cases
    from dlog_rho.runner import run_generic

    source = files("dlog_rho.solvers").joinpath("bsgs_generic.py").read_text()
    cases = rho_cases("bsgs-test", bits=32, groups=1, targets=3)
    result = run_generic(source, cases, sandbox=False, timeout=120)
    assert result["all_correct"], result
    for case, measured in zip(cases, result["cases"]):
        m = isqrt(case["q"]) + 1
        assert m <= measured["ops"] <= 2 * m + 64  # m baby steps + at most m giant steps (+ one pow)
