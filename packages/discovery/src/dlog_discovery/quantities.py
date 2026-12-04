"""Quantities that conjectures may talk about.  Each has an exact Lean counterpart in
``lean/Semaev/Finite.lean`` (except ``unsat_degree``, which is empirical only)."""
from __future__ import annotations

import math
import random
from collections import Counter
from itertools import combinations

from .field import Field, field

FB_KINDS = ("lowdeg", "shifted", "random", "frobenius", "power_image")


def resolve_k(spec: dict, n: int) -> int:
    k = spec.get("k", "ceil(n/2)")
    if isinstance(k, int):
        value = k
    else:
        value = int(eval_int_expr(str(k), {"n": n}))
    if not 1 <= value <= n:
        raise ValueError(f"factor-base dimension k={value} out of range for n={n}")
    return value


def fb_basis(spec: dict, n: int) -> list[int] | None:
    """Explicit F2-basis masks of a subspace factor base (None for non-subspace kinds)."""
    F = field(n)
    kind = spec["kind"]
    k = resolve_k(spec, n)
    if kind == "lowdeg":
        return [1 << i for i in range(k)]
    if kind == "shifted":
        s = int(spec.get("shift", 1))
        return [F.ext.power(2, s + i) for i in range(k)]
    if kind == "random":
        rng = random.Random(int(spec.get("seed", 0)) * 1000 + n)
        return [rng.randrange(1, F.size) for _ in range(k)]
    if kind == "frobenius":
        j = int(spec.get("power", 1))
        return [F.ext.power(1 << i, 1 << j) for i in range(k)]
    if kind == "power_image":
        return None
    raise ValueError(f"unknown factor-base kind {kind!r}; use one of {FB_KINDS}")


def fb_elements(spec: dict, n: int) -> list[int]:
    basis = fb_basis(spec, n)
    if basis is not None:
        span = [0]
        for b in basis:
            span = span + [s ^ b for s in span]
        return sorted(set(span))
    F = field(n)
    k = resolve_k(spec, n)
    e = int(spec.get("exponent", 3))
    if not 1 <= e <= 64:
        raise ValueError("exponent out of range")
    return sorted({F.pow(v, e) for v in range(1 << k)})


def lean_fb(spec: dict, n: int) -> str:
    basis = fb_basis(spec, n)
    if basis is not None:
        return "(.span [" + ", ".join(str(b) for b in basis) + "])"
    return f"(.powImage {resolve_k(spec, n)} {int(spec.get('exponent', 3))})"


def fb_size(n: int, spec: dict, B: int = 1) -> int:
    return len(fb_elements(spec, n))


def decomp2_count(n: int, spec: dict, B: int = 1) -> int:
    F = field(n)
    els = fb_elements(spec, n)
    zs: set[int] = set()
    for i, x1 in enumerate(els):
        for x2 in els[i:]:
            zs.update(F.s3_roots(B, x1, x2))
    return len(zs)


def decomp3_count(n: int, spec: dict, B: int = 1) -> int:
    F = field(n)
    els = fb_elements(spec, n)
    us: set[int] = set()
    for i, x1 in enumerate(els):
        for x2 in els[i:]:
            us.update(F.s3_roots(B, x1, x2))
    zs: set[int] = set()
    for u in us:
        for x3 in els:
            zs.update(F.s3_roots(B, u, x3))
    return len(zs)


# ---------------------------------------------------------------------------
# Boolean XL: degree at which a contradiction (1) appears in the Macaulay span
# ---------------------------------------------------------------------------

def _anf_vector(F: Field, basis: list[int], offset: int) -> list[Counter]:
    """Coordinates of x = sum_i v_{offset+i} * basis_i as Boolean polynomials (Counter of masks)."""
    vec = [Counter() for _ in range(F.n)]
    for i, b in enumerate(basis):
        for bit in range(F.n):
            if (b >> bit) & 1:
                vec[bit][1 << (offset + i)] ^= 1
    return vec


def _const_vector(F: Field, value: int) -> list[Counter]:
    return [Counter({0: 1}) if (value >> bit) & 1 else Counter() for bit in range(F.n)]


def _vars_vector(F: Field, offset: int) -> list[Counter]:
    return [Counter({1 << (offset + bit): 1}) for bit in range(F.n)]


def _clean(c: Counter) -> Counter:
    return Counter({m: 1 for m, v in c.items() if v & 1})


def _poly_mul(a: Counter, b: Counter) -> Counter:
    out: Counter = Counter()
    for m1 in a:
        for m2 in b:
            out[m1 | m2] ^= 1
    return _clean(out)


def _vec_mul(F: Field, x: list[Counter], y: list[Counter]) -> list[Counter]:
    out = [Counter() for _ in range(F.n)]
    for i in range(F.n):
        if not x[i]:
            continue
        for j in range(F.n):
            if not y[j]:
                continue
            prod = _poly_mul(x[i], y[j])
            img = F.mul(1 << i, 1 << j)
            for bit in range(F.n):
                if (img >> bit) & 1:
                    for m in prod:
                        out[bit][m] ^= 1
    return [_clean(c) for c in out]


def _vec_add(*vs: list[Counter]) -> list[Counter]:
    out = [Counter() for _ in range(len(vs[0]))]
    for v in vs:
        for i, c in enumerate(v):
            for m, val in c.items():
                out[i][m] ^= val
    return [_clean(c) for c in out]


def _s3_vec(F: Field, B: int, x1, x2, x3) -> list[Counter]:
    p = _vec_add(_vec_mul(F, x1, x2), _vec_mul(F, x1, x3), _vec_mul(F, x2, x3))
    return _vec_add(_vec_mul(F, p, p), _vec_mul(F, _vec_mul(F, x1, x2), x3), _const_vector(F, B))


def xl_unsat_degree(polys: list[Counter], nvars: int, max_degree: int = 6) -> int | None:
    """Smallest D such that 1 lies in span{m*f : deg m + deg f <= D} (Boolean ring)."""
    polys = [p for p in polys if p]
    for D in range(max(max(bin(m).count("1") for m in p) for p in polys), max_degree + 1):
        monos = [0]
        for d in range(1, D + 1):
            for combo in combinations(range(nvars), d):
                monos.append(sum(1 << v for v in combo))
        index = {m: i for i, m in enumerate(monos)}
        basis: dict[int, int] = {}
        found = False
        for f in polys:
            df = max(bin(m).count("1") for m in f)
            for mult in monos:
                if bin(mult).count("1") > D - df:
                    continue
                prod: Counter = Counter()
                for m in f:
                    prod[m | mult] ^= 1
                row = 0
                for m, v in prod.items():
                    if v & 1:
                        row ^= 1 << index[m]
                while row:
                    pivot = row.bit_length() - 1
                    if pivot in basis:
                        row ^= basis[pivot]
                    else:
                        basis[pivot] = row
                        break
                if 0 in basis:
                    found = True
                    break
            if found:
                break
        if found:
            return D
    return None


def unsat_degree(n: int, spec: dict, B: int = 1, t: int = 2, samples: int = 4, seed: int = 0,
                 max_degree: int = 5) -> dict:
    """Max over sampled targets z with no decomposition of the Boolean-XL contradiction degree."""
    F = field(n)
    basis = fb_basis(spec, n)
    if basis is None:
        raise ValueError("unsat_degree needs a subspace factor base")
    k = len(basis)
    if t == 2:
        good = set()
        els = fb_elements(spec, n)
        for i, x1 in enumerate(els):
            for x2 in els[i:]:
                good.update(F.s3_roots(B, x1, x2))
    elif t == 3:
        good = set()
        els = fb_elements(spec, n)
        us = set()
        for i, x1 in enumerate(els):
            for x2 in els[i:]:
                us.update(F.s3_roots(B, x1, x2))
        for u in us:
            for x3 in els:
                good.update(F.s3_roots(B, u, x3))
    else:
        raise ValueError("t must be 2 or 3")
    rng = random.Random(seed * 7919 + n)
    degrees = []
    attempts = 0
    while len(degrees) < samples and attempts < 50 * samples:
        attempts += 1
        z = rng.randrange(1, F.size)
        if z in good:
            continue
        if t == 2:
            x1, x2 = _anf_vector(F, basis, 0), _anf_vector(F, basis, k)
            polys = _s3_vec(F, B, x1, x2, _const_vector(F, z))
            nvars = 2 * k
        else:
            u = _vars_vector(F, 0)
            x1, x2, x3 = (_anf_vector(F, basis, n + i * k) for i in range(3))
            polys = _s3_vec(F, B, x1, x2, u) + _s3_vec(F, B, u, x3, _const_vector(F, z))
            nvars = n + 3 * k
        degrees.append(xl_unsat_degree(polys, nvars, max_degree))
    finite = [d for d in degrees if d is not None]
    return {"max": max(finite) if len(finite) == len(degrees) and finite else None,
            "degrees": degrees, "samples": len(degrees)}


QUANTITIES = {"fb_size": fb_size, "decomp2_count": decomp2_count, "decomp3_count": decomp3_count}
LEAN_QUANTITY = {"fb_size": "fbSize", "decomp2_count": "decomp2Count", "decomp3_count": "decomp3Count"}
# largest n for which Lean evaluation (native_decide) of each quantity is practical
LEAN_MAX_N = {"fb_size": 16, "decomp2_count": 10, "decomp3_count": 9}
PY_MAX_N = {"fb_size": 16, "decomp2_count": 16, "decomp3_count": 13}


# ---------------------------------------------------------------------------
# A tiny, safe integer expression language shared by Python and Lean
# ---------------------------------------------------------------------------
import ast as _ast

_ALLOWED_FUNCS = {"ceil_div", "min", "max", "pow2"}


def _check_expr(node: _ast.AST, names: set[str]) -> None:
    if isinstance(node, _ast.Expression):
        return _check_expr(node.body, names)
    if isinstance(node, _ast.BinOp) and isinstance(node.op, (_ast.Add, _ast.Sub, _ast.Mult, _ast.FloorDiv, _ast.Pow, _ast.Mod)):
        _check_expr(node.left, names)
        _check_expr(node.right, names)
        return
    if isinstance(node, _ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return
    if isinstance(node, _ast.Name) and node.id in names:
        return
    if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Name) and node.func.id in _ALLOWED_FUNCS and not node.keywords:
        for arg in node.args:
            _check_expr(arg, names)
        return
    raise ValueError(f"unsupported expression element: {_ast.dump(node)[:80]}")


def eval_int_expr(text: str, env: dict[str, int]) -> int:
    text = text.replace("ceil(n/2)", "ceil_div(n, 2)").replace("ceil(n/3)", "ceil_div(n, 3)")
    tree = _ast.parse(text, mode="eval")
    _check_expr(tree, set(env))
    funcs = {"ceil_div": lambda a, b: -(-a // b), "min": min, "max": max, "pow2": lambda a: 1 << a}
    value = eval(compile(tree, "<expr>", "eval"), {"__builtins__": {}}, {**funcs, **env})  # noqa: S307 - AST-checked
    if not isinstance(value, int) or abs(value) > 1 << 64:
        raise ValueError("expression must produce a bounded integer")
    return value


def lean_int_expr(text: str, env: dict[str, int], int_notation: str = "ℤ") -> str:
    """Translate an integer expression to a Lean `Int` term with variables substituted.

    int_notation is "ℤ" for files importing Mathlib and "Int" for core-only files."""
    text = text.replace("ceil(n/2)", "ceil_div(n, 2)").replace("ceil(n/3)", "ceil_div(n, 3)")
    tree = _ast.parse(text, mode="eval")
    _check_expr(tree, set(env))

    def go(node) -> str:
        if isinstance(node, _ast.Expression):
            return go(node.body)
        if isinstance(node, _ast.Constant):
            return f"({node.value} : {int_notation})"
        if isinstance(node, _ast.Name):
            value = env[node.id]
            # a string env value is an already-formed term (e.g. "(n : ℤ)") for symbolic mode
            return f"({value})" if isinstance(value, str) else f"({value} : {int_notation})"
        if isinstance(node, _ast.BinOp):
            op = {_ast.Add: "+", _ast.Sub: "-", _ast.Mult: "*", _ast.FloorDiv: "/", _ast.Mod: "%"}.get(type(node.op))
            if isinstance(node.op, _ast.Pow):
                return f"({go(node.left)} ^ ({go(node.right)}).toNat)"
            return f"({go(node.left)} {op} {go(node.right)})"
        if isinstance(node, _ast.Call):
            name = node.func.id
            args = [go(a) for a in node.args]
            if name == "pow2":
                return f"((2 : {int_notation}) ^ ({args[0]}).toNat)"
            if name == "ceil_div":
                return f"(-((-{args[0]}) / {args[1]}))"
            return f"({name} {args[0]} {args[1]})"
        raise ValueError("unsupported")

    return go(tree)
