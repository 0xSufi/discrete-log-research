"""JSON schema for machine-checkable conjectures and its validator.

A conjecture compares a *quantity* of a factor base V ⊂ F_{2^n} (curve E_B: Y²+XY = X³+B)
against an integer expression in n and k, or against the same quantity for a second factor base,
for every n in ``n_range`` (8 ≤ n ≤ 16)::

    {"title": "...", "statement": "natural-language claim",
     "quantity": "fb_size" | "decomp2_count" | "decomp3_count" | "unsat_degree",
     "factor_base": {"kind": "lowdeg"|"shifted"|"random"|"frobenius"|"power_image",
                     "k": "ceil(n/2)" | int, "shift": int, "seed": int, "power": int, "exponent": int},
     "B": 1, "t": 2,
     "relation": "==" | "<=" | ">=" | "<" | ">",
     "rhs": {"expr": "pow2(2*k - 1)"}  or  {"factor_base": {...}},
     "n_range": [8, 12]}

Universal over n in n_range and, for kind "random", over seeds 0..2 (fixed).
"""
from __future__ import annotations

import json
import re
from typing import Any

from .quantities import FB_KINDS, eval_int_expr, resolve_k

QUANTITIES = ("fb_size", "decomp2_count", "decomp3_count", "unsat_degree")
RELATIONS = ("==", "<=", ">=", "<", ">")
RANDOM_SEEDS = (0, 1, 2)


class ConjectureError(ValueError):
    pass


def _fb(spec: Any, where: str) -> dict:
    if not isinstance(spec, dict):
        raise ConjectureError(f"{where} must be an object")
    allowed = {"kind", "k", "shift", "seed", "power", "exponent"}
    extra = set(spec) - allowed
    if extra:
        raise ConjectureError(f"{where} has unknown keys {sorted(extra)}")
    if spec.get("kind") not in FB_KINDS and spec.get("kind") != "interval":
        raise ConjectureError(f"{where}.kind must be one of {FB_KINDS} (or 'interval' with field Fp)")
    out = {"kind": spec["kind"], "k": spec.get("k", "ceil(n/2)")}
    for key, low, high in (("shift", 0, 15), ("seed", 0, 10**6), ("power", 0, 15), ("exponent", 1, 64)):
        if key in spec:
            value = spec[key]
            if isinstance(value, str):  # allow constant expressions such as "pow2(1) + 1"
                try:
                    value = eval_int_expr(value, {})
                except (ValueError, SyntaxError) as error:
                    raise ConjectureError(f"{where}.{key}: {error}") from error
            if not isinstance(value, int) or not low <= value <= high:
                raise ConjectureError(f"{where}.{key} must be an integer in [{low}, {high}]")
            out[key] = value
    if out["kind"] == "random":
        out.pop("seed", None)  # random factor bases are quantified over the fixed seeds
    if out["kind"] == "power_image":
        out.setdefault("exponent", 3)
    return out


def validate(raw: Any) -> dict:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as error:
            raise ConjectureError(f"not JSON: {error}") from error
    if not isinstance(raw, dict):
        raise ConjectureError("conjecture must be a JSON object")
    quantity = raw.get("quantity")
    if quantity not in QUANTITIES:
        raise ConjectureError(f"quantity must be one of {QUANTITIES}")
    field_kind = raw.get("field", "F2n")
    if field_kind not in ("F2n", "Fp"):
        raise ConjectureError('field must be "F2n" (binary, default) or "Fp" (prime field)')
    if field_kind == "Fp":
        from .primefield import FP_QUANTITIES

        if quantity not in FP_QUANTITIES:
            raise ConjectureError(f"field Fp supports only {sorted(FP_QUANTITIES)}")
    relation = raw.get("relation")
    if relation not in RELATIONS:
        raise ConjectureError(f"relation must be one of {RELATIONS}")
    n_range = raw.get("n_range", [8, 12])
    if (not isinstance(n_range, list) or len(n_range) != 2 or not all(isinstance(v, int) for v in n_range)
            or not 8 <= n_range[0] <= n_range[1] <= 16):
        raise ConjectureError("n_range must be [lo, hi] with 8 <= lo <= hi <= 16")
    B = raw.get("B", 1)
    if not isinstance(B, int) or not 1 <= B < 256:
        raise ConjectureError("B must be an integer in [1, 255]")
    t = raw.get("t", 2)
    if t not in (2, 3):
        raise ConjectureError("t must be 2 or 3")
    if field_kind == "Fp" and (B != 1 or t != 2):
        raise ConjectureError("B and t apply to the binary curve only; Fp fixes y^2 = x^3 + x + 1 and t = 2")
    fb = _fb(raw.get("factor_base"), "factor_base")
    if field_kind == "Fp" and fb["kind"] != "interval":
        raise ConjectureError('field Fp uses interval factor bases: {"kind": "interval", "k": ...} '
                              '(V = {2, ..., 2^k} as candidate x-coordinates)')
    if field_kind == "F2n" and fb["kind"] == "interval":
        raise ConjectureError('kind "interval" needs "field": "Fp"')
    rhs = raw.get("rhs")
    if not isinstance(rhs, dict) or len(rhs) != 1:
        raise ConjectureError("rhs must be {'expr': ...} or {'factor_base': {...}}")
    if "expr" in rhs:
        expr = str(rhs["expr"])
        if len(expr) > 200:
            raise ConjectureError("rhs.expr too long")
        out_rhs: dict = {"expr": expr}
    elif "factor_base" in rhs:
        out_rhs = {"factor_base": _fb(rhs["factor_base"], "rhs.factor_base")}
    else:
        raise ConjectureError("rhs must contain expr or factor_base")
    if quantity == "unsat_degree" and fb["kind"] == "power_image":
        raise ConjectureError("unsat_degree needs a subspace factor base")
    if field_kind == "Fp" and "factor_base" in out_rhs and out_rhs["factor_base"]["kind"] != "interval":
        raise ConjectureError('field Fp uses interval factor bases on both sides')
    title = str(raw.get("title", ""))[:200] or f"{quantity} {relation} rhs"
    statement = str(raw.get("statement", ""))[:2000]
    conj = {"title": title, "statement": statement, "quantity": quantity, "field": field_kind,
            "factor_base": fb, "B": B, "t": t, "relation": relation, "rhs": out_rhs, "n_range": n_range}
    # make sure every expression evaluates on the whole range
    for n in range(n_range[0], n_range[1] + 1):
        try:
            k = resolve_k(fb, n)
            if "expr" in out_rhs:
                eval_int_expr(out_rhs["expr"], {"n": n, "k": k})
            else:
                resolve_k(out_rhs["factor_base"], n)
        except (ValueError, SyntaxError, ZeroDivisionError) as error:
            raise ConjectureError(f"expression fails at n={n}: {error}") from error
    return conj


def extract_json(text: str) -> Any:
    """Pull the first JSON object out of an LLM reply."""
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = match.group(1) if match else None
    if candidate is None:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise ConjectureError("no JSON object in reply")
        candidate = text[start : end + 1]
    try:
        return json.loads(candidate)
    except ValueError:
        pass
    # LLMs often put LaTeX (\\alpha, \\{) inside strings: escape stray backslashes and retry
    repaired = re.sub(r'\\(\\|["/]|u[0-9a-fA-F]{4})|\\', lambda m: m.group(0) if m.group(1) else "\\\\", candidate)
    try:
        return json.loads(repaired)
    except ValueError as error:
        raise ConjectureError(f"reply JSON does not parse: {error}") from error
