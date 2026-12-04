"""Render a parsed conjecture spec as a LaTeX formula for the dashboard.

The spec is the validated JSON form (see ``schema.py``); the renderer mirrors its
semantics exactly — the same expression whitelist, the same factor-base definitions as
``quantities.fb_basis`` — and returns ``None`` for anything it does not recognise, so the
dashboard falls back to the plain-text statement.
"""
from __future__ import annotations

import ast
from typing import Any

_RELATIONS = {"==": "=", "<=": r"\le", ">=": r"\ge", "<": "<", ">": ">"}

# Quantity symbols; V is replaced by the factor-base name in use.
_QUANTITIES = {
    "fb_size": r"\lvert V \rvert",
    "decomp2_count": r"D_2(V)",
    "decomp3_count": r"D_3(V)",
    "unsat_degree": r"d_{\mathrm{XL}}(V)",
}


def _operand(parent: ast.BinOp, child: ast.AST, right: bool = False) -> str:
    """Child rendered as an operand of parent, parenthesised only where precedence requires."""
    latex = _expr(child)
    if not isinstance(child, ast.BinOp) or isinstance(child.op, (ast.FloorDiv, ast.Pow)):
        return latex  # atoms, fractions and powers are self-delimiting
    if isinstance(parent.op, ast.Pow):
        return rf"\left({latex}\right)"
    if isinstance(parent.op, (ast.Mult, ast.Mod)) and isinstance(child.op, (ast.Add, ast.Sub)):
        return rf"\left({latex}\right)"
    if isinstance(parent.op, ast.Sub) and right and isinstance(child.op, (ast.Add, ast.Sub)):
        return rf"\left({latex}\right)"
    return latex


def _expr(node: ast.AST) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return str(node.value)
    if isinstance(node, ast.Name) and node.id in ("n", "k"):
        return node.id
    if isinstance(node, ast.BinOp):
        left, right = _operand(node, node.left), _operand(node, node.right, right=True)
        if isinstance(node.op, ast.Add):
            return f"{left} + {right}"
        if isinstance(node.op, ast.Sub):
            return f"{left} - {right}"
        if isinstance(node.op, ast.Mult):
            return f"{left} \\, {right}"
        if isinstance(node.op, ast.FloorDiv):
            return rf"\left\lfloor \frac{{{_expr(node.left)}}}{{{_expr(node.right)}}} \right\rfloor"
        if isinstance(node.op, ast.Pow):
            return rf"{left}^{{{_expr(node.right)}}}"
        if isinstance(node.op, ast.Mod):
            return rf"{left} \bmod {right}"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
        args = [_expr(arg) for arg in node.args]
        if node.func.id == "pow2" and len(args) == 1:
            return rf"2^{{{args[0]}}}"
        if node.func.id == "ceil_div" and len(args) == 2:
            return rf"\left\lceil \frac{{{args[0]}}}{{{args[1]}}} \right\rceil"
        if node.func.id in ("min", "max") and args:
            return rf"\{node.func.id}\left({', '.join(args)}\right)"
    raise ValueError(f"unsupported expression element: {ast.dump(node)[:80]}")


def expr_to_latex(text: str) -> str:
    """An integer expression in the schema's whitelist language, as LaTeX."""
    text = text.replace("ceil(n/2)", "ceil_div(n, 2)").replace("ceil(n/3)", "ceil_div(n, 3)")
    return _expr(ast.parse(text, mode="eval").body)


def _k_latex(k: Any) -> str:
    return str(k) if isinstance(k, int) else expr_to_latex(str(k))


def _factor_base(fb: dict, name: str) -> tuple[str, str | None]:
    """(symbol, definition) for a factor base; the definition is None when the symbol says it all."""
    kind = fb.get("kind")
    k = _k_latex(fb.get("k", "ceil(n/2)"))
    if kind == "lowdeg":
        return name, rf"{name} = \mathrm{{span}}\{{1, \alpha, \dots, \alpha^{{{k} - 1}}\}}"
    if kind == "shifted":
        s = int(fb.get("shift", 1))
        return name, rf"{name} = \mathrm{{span}}\{{\alpha^{{{s}}}, \dots, \alpha^{{{s} + {k} - 1}}\}}"
    if kind == "random":
        return name, rf"{name} \subset \mathbb{{F}}_{{2^n}} \text{{ random subspace, }} \dim {name} = {k}"
    if kind == "frobenius":
        j = int(fb.get("power", 1))
        return name, rf"{name} = \mathrm{{span}}\{{1, \alpha^{{2^{{{j}}}}}, \dots, \alpha^{{({k} - 1) \, 2^{{{j}}}}}\}}"
    if kind == "power_image":
        e = int(fb.get("exponent", 3))
        return name, rf"{name} = \{{v^{{{e}}} : v \in \mathrm{{span}}\{{1, \alpha, \dots, \alpha^{{{k} - 1}}\}} \}}"
    if kind == "interval":
        return name, rf"{name} = \{{2, \dots, 2^{{{k}}}\}} \subset \mathbb{{F}}_p"
    raise ValueError(f"unknown factor-base kind {kind!r}")


def spec_to_latex(spec: dict) -> str | None:
    """A whole conjecture as one display formula, or None if the spec is not renderable."""
    try:
        quantity = _QUANTITIES[spec["quantity"]]
        relation = _RELATIONS[spec["relation"]]
        low, high = spec["n_range"]
        name_v, def_v = _factor_base(spec["factor_base"], "V")
        lhs = quantity.replace("V", name_v)
        rhs_spec = spec["rhs"]
        definitions = [def_v]
        if "expr" in rhs_spec:
            rhs = expr_to_latex(rhs_spec["expr"])
        else:
            name_w, def_w = _factor_base(rhs_spec["factor_base"], "W")
            rhs = quantity.replace("V", name_w)
            definitions.append(def_w)
        body = rf"\forall\, n \in \{{{low}, \dots, {high}\}}:\quad {lhs} \;{relation}\; {rhs}"
        definitions = [d for d in definitions if d]
        if definitions:
            body += r",\qquad " + r",\qquad ".join(definitions)
        if spec.get("field", "F2n") == "Fp":
            body += r",\qquad p = \text{least prime} \ge 2^n,\; y^2 = x^3 + x + 1"
        elif spec.get("B", 1) != 1:
            body += rf",\qquad B = {spec['B']}"
        return body
    except (KeyError, TypeError, ValueError, SyntaxError):
        return None
