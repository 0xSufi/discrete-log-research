"""Python falsification of conjectures on small fields (fixed seeds, exhaustive in n_range)."""
from __future__ import annotations

import operator
import time

from .quantities import PY_MAX_N, QUANTITIES, eval_int_expr, resolve_k, unsat_degree
from .schema import RANDOM_SEEDS

OPS = {"==": operator.eq, "<=": operator.le, ">=": operator.ge, "<": operator.lt, ">": operator.gt}


def instances(conj: dict) -> list[tuple[int, dict, dict | None]]:
    """All (n, factor_base, rhs_factor_base) instances the conjecture quantifies over."""
    lo, hi = conj["n_range"]
    out = []
    for n in range(lo, hi + 1):
        fbs = [conj["factor_base"]]
        if conj["factor_base"]["kind"] == "random":
            fbs = [{**conj["factor_base"], "seed": s} for s in RANDOM_SEEDS]
        for fb in fbs:
            rhs_fb = conj["rhs"].get("factor_base")
            if rhs_fb is not None and rhs_fb["kind"] == "random":
                for s in RANDOM_SEEDS:
                    out.append((n, fb, {**rhs_fb, "seed": s}))
            else:
                out.append((n, fb, rhs_fb))
    return out


def evaluate(conj: dict, n: int, fb: dict, rhs_fb: dict | None) -> tuple[int | None, int]:
    if conj.get("field", "F2n") == "Fp":
        from .primefield import FP_QUANTITIES

        q = conj["quantity"]
        lhs = FP_QUANTITIES[q](n, fb)
        if rhs_fb is None:
            rhs = eval_int_expr(conj["rhs"]["expr"], {"n": n, "k": resolve_k(fb, n)})
        else:
            rhs = FP_QUANTITIES[q](n, rhs_fb)
        return lhs, rhs
    q = conj["quantity"]
    if q == "unsat_degree":
        lhs = unsat_degree(n, fb, conj["B"], conj["t"], samples=3, seed=0)["max"]
    else:
        lhs = QUANTITIES[q](n, fb, conj["B"])
    if rhs_fb is None:
        rhs = eval_int_expr(conj["rhs"]["expr"], {"n": n, "k": resolve_k(fb, n)})
    elif q == "unsat_degree":
        rhs = unsat_degree(n, rhs_fb, conj["B"], conj["t"], samples=3, seed=0)["max"]
    else:
        rhs = QUANTITIES[q](n, rhs_fb, conj["B"])
    return lhs, rhs


def max_n(conj: dict) -> int:
    if conj.get("field", "F2n") == "Fp":
        from .primefield import FP_MAX_N

        return FP_MAX_N[conj["quantity"]]
    if conj["quantity"] == "unsat_degree":
        return 10 if conj["t"] == 2 else 8
    return PY_MAX_N[conj["quantity"]]


def falsify(conj: dict, budget_seconds: float = 120.0) -> dict:
    """Return {"status": "falsified"|"survived", "counterexample", "checked"}."""
    started = time.monotonic()
    checked = []
    for n, fb, rhs_fb in instances(conj):
        if n > max_n(conj):
            checked.append({"n": n, "skipped": "beyond Python evaluation limit"})
            continue
        if time.monotonic() - started > budget_seconds:
            checked.append({"n": n, "skipped": "time budget"})
            continue
        lhs, rhs = None, None
        try:
            lhs, rhs = evaluate(conj, n, fb, rhs_fb)
        except ValueError as error:  # e.g. an Fp interval too large to check exhaustively
            checked.append({"n": n, "skipped": str(error)[:200]})
            continue
        record = {"n": n, "factor_base": fb, "lhs": lhs, "rhs": rhs}
        if rhs_fb is not None:
            record["rhs_factor_base"] = rhs_fb
        checked.append(record)
        if lhs is None or rhs is None:
            record["undetermined"] = True
            continue
        if not OPS[conj["relation"]](lhs, rhs):
            return {"status": "falsified", "counterexample": record, "checked": checked}
    complete = all("skipped" not in r and not r.get("undetermined") for r in checked)
    return {"status": "survived", "counterexample": None, "checked": checked, "complete": complete}
