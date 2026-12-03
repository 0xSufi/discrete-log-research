"""The conjecture spec -> LaTeX renderer."""
from dlog_discovery.latex import expr_to_latex, spec_to_latex


def test_expressions():
    assert expr_to_latex("n // 2 + k") == r"\left\lfloor \frac{n}{2} \right\rfloor + k"
    assert expr_to_latex("pow2(2*k - 1)") == r"2^{2 \, k - 1}"
    assert expr_to_latex("ceil(n/2) * (ceil(n/2) - 1) // 2") == (
        r"\left\lfloor \frac{\left\lceil \frac{n}{2} \right\rceil \, "
        r"\left(\left\lceil \frac{n}{2} \right\rceil - 1\right)}{2} \right\rfloor")
    assert expr_to_latex("min(pow2(n), pow2(k))") == r"\min\left(2^{n}, 2^{k}\right)"
    assert expr_to_latex("2**k * (2**k - 1) // 2") == (
        r"\left\lfloor \frac{2^{k} \, \left(2^{k} - 1\right)}{2} \right\rfloor")


def test_spec_with_expression_rhs():
    # conjecture #170 from the live database
    spec = {"quantity": "decomp3_count", "factor_base": {"kind": "shifted", "k": 4, "shift": 2},
            "B": 1, "t": 2, "relation": ">=", "rhs": {"expr": "n // 2 + k"}, "n_range": [8, 16]}
    latex = spec_to_latex(spec)
    assert latex == (r"\forall\, n \in \{8, \dots, 16\}:\quad D_3(V) \;\ge\; "
                     r"\left\lfloor \frac{n}{2} \right\rfloor + k,\qquad "
                     r"V = \mathrm{span}\{\alpha^{2}, \dots, \alpha^{2 + 4 - 1}\}")


def test_spec_comparing_two_factor_bases():
    # conjecture #14: Frobenius-twisted basis vs low-degree basis
    spec = {"quantity": "decomp2_count",
            "factor_base": {"kind": "frobenius", "k": 3, "power": 1},
            "relation": "==", "rhs": {"factor_base": {"kind": "lowdeg", "k": 3}},
            "B": 1, "t": 2, "n_range": [8, 8]}
    latex = spec_to_latex(spec)
    assert r"D_2(V) \;=\; D_2(W)" in latex
    assert r"V = \mathrm{span}\{1, \alpha^{2^{1}}, \dots" in latex
    assert r"W = \mathrm{span}\{1, \alpha, \dots, \alpha^{3 - 1}\}" in latex


def test_spec_default_k_and_b():
    spec = {"quantity": "unsat_degree", "factor_base": {"kind": "lowdeg"},
            "relation": "<=", "rhs": {"expr": "k + 2"}, "n_range": [8, 16], "B": 5}
    latex = spec_to_latex(spec)
    assert r"d_{\mathrm{XL}}(V) \;\le\; k + 2" in latex
    assert r"\alpha^{\left\lceil \frac{n}{2} \right\rceil - 1}" in latex
    assert r"B = 5" in latex


def test_unrenderable_specs_return_none():
    assert spec_to_latex({"quantity": "nonsense"}) is None
    assert spec_to_latex({}) is None
    assert spec_to_latex({"quantity": "fb_size", "relation": "==", "n_range": [8, 8],
                          "factor_base": {"kind": "lowdeg", "k": 2},
                          "rhs": {"expr": "__import__('os')"}}) is None
