#!/usr/bin/env python3
"""Export a certified chained-S3 relation from ``dlog-algebra`` JSON to a Lean certificate.

Usage::

    python scripts/export_lean_cert.py [lean/certificates/note7-result.json] [lean/Semaev/Certificates.lean]

The generated module is checked by ``lake build`` in ``lean/``.  It contains

* kernel ``decide`` checks of the S3 values, curve membership and assignment bits on the
  computable GF(2^12) model in ``Semaev/CertBase.lean``;
* for every characteristic-2 field ``K`` with a root ``α`` of the field polynomial, polynomial
  identity proofs (``linear_combination`` with exporter-computed cofactors) that the exported
  points lie on the curve and satisfy both chained S3 equations, which are then combined with
  Theorem 1 (``S3_iff``) and Theorem 2 (``solves_iff``).

The exporter deliberately does **not** validate the relation itself: Lean is the checker.  A
tampered JSON produces a Lean file that fails to build.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Integer polynomials in α, represented as dict exponent -> int coefficient.
# ---------------------------------------------------------------------------
Poly = dict[int, int]


def p_norm(p: Poly) -> Poly:
    return {e: c for e, c in p.items() if c}


def p_add(*ps: Poly) -> Poly:
    out: Poly = {}
    for p in ps:
        for e, c in p.items():
            out[e] = out.get(e, 0) + c
    return p_norm(out)


def p_neg(p: Poly) -> Poly:
    return {e: -c for e, c in p.items()}


def p_mul(a: Poly, b: Poly) -> Poly:
    out: Poly = {}
    for e1, c1 in a.items():
        for e2, c2 in b.items():
            out[e1 + e2] = out.get(e1 + e2, 0) + c1 * c2
    return p_norm(out)


def p_const(c: int) -> Poly:
    return p_norm({0: c})


def iota(a: int) -> Poly:
    """Bit mask -> Σ bit_i α^i (the Lean `ι α a`)."""
    return {i: 1 for i in range(12) if (a >> i) & 1}


def gf2_divmod(num: Poly, den: Poly) -> tuple[Poly, Poly]:
    """Divide polynomials over GF(2) (coefficients reduced mod 2)."""
    rem = {e for e, c in num.items() if c % 2}
    dset = {e for e, c in den.items() if c % 2}
    ddeg = max(dset)
    quot: set[int] = set()
    while rem and max(rem) >= ddeg:
        shift = max(rem) - ddeg
        quot ^= {shift}
        rem ^= {e + shift for e in dset}
    return {e: 1 for e in quot}, {e: 1 for e in rem}


def certificate(expr: Poly, modulus: Poly) -> tuple[Poly, Poly]:
    """Return (q, r) with expr = q*f + 2*r over ℤ when expr ≡ 0 (mod 2, f).

    For a false identity the returned cofactors simply do not satisfy the equation, so the Lean
    `linear_combination` step fails.
    """
    q, _ = gf2_divmod(expr, modulus)
    rest = p_add(expr, p_neg(p_mul(q, modulus)))
    r = {e: c // 2 for e, c in rest.items()}
    return q, p_norm(r)


def lean_poly(p: Poly) -> str:
    if not p:
        return "0"
    terms = []
    for e in sorted(p):
        c = p[e]
        mon = "1" if e == 0 else ("α" if e == 1 else f"α ^ {e}")
        terms.append(f"({c}) * {mon}")
    return " + ".join(terms)


def lean_iota_rhs(a: int) -> str:
    bits = [i for i in range(12) if (a >> i) & 1]
    if not bits:
        return "0"
    return " + ".join("1" if i == 0 else ("α" if i == 1 else f"α ^ {i}") for i in bits)


# GF(2^12) helpers, only to compute inverses for the non-vanishing certificates.
def gf_mul(a: int, b: int, modulus: int) -> int:
    product = 0
    while b:
        if b & 1:
            product ^= a
        a <<= 1
        b >>= 1
    degree = modulus.bit_length() - 1
    while product.bit_length() > degree:
        product ^= modulus << (product.bit_length() - degree - 1)
    return product


def gf_inv(a: int, modulus: int) -> int:
    size = 1 << (modulus.bit_length() - 1)
    result, base, exponent = 1, a, size - 2
    while exponent:
        if exponent & 1:
            result = gf_mul(result, base, modulus)
        base = gf_mul(base, base, modulus)
        exponent >>= 1
    return result


def s3_poly(B: Poly, x1: Poly, x2: Poly, x3: Poly) -> Poly:
    pair = p_add(p_mul(x1, x2), p_mul(x1, x3), p_mul(x2, x3))
    return p_add(p_mul(pair, pair), p_mul(p_mul(x1, x2), x3), B)


def curve_poly(A: Poly, B: Poly, x: Poly, y: Poly) -> Poly:
    """y² + xy - (x³ + A x² + B)."""
    lhs = p_add(p_mul(y, y), p_mul(x, y))
    rhs = p_add(p_mul(p_mul(x, x), x), p_mul(A, p_mul(x, x)), B)
    return p_add(lhs, p_neg(rhs))


def main() -> None:
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "lean/certificates/note7-result.json"
    target = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "lean/Semaev/Certificates.lean"
    data = json.loads(source.read_text())
    params = data["parameters"]
    modulus_int = int(params["field_modulus"])
    if (params["n"], params["k"], params["t"]) != (12, 4, 3) or modulus_int != 4105:
        raise SystemExit("this exporter targets the note-#7 parameters n=12, k=4, t=3, modulus 4105")
    attempt = data["attempt"]
    dec = attempt["decoded"]
    cc = attempt["curve_certificate"]
    u1, x1, x2, x3 = int(dec["u1"]), int(dec["x1"]), int(dec["x2"]), int(dec["x3"])
    fp = cc["factor_points"]
    pts = {
        "P1": (x1, int(fp[0]["y"])),
        "P2": (x2, int(fp[1]["y"])),
        "P3": (x3, int(fp[2]["y"])),
        "U": (u1, int(cc["intermediate"]["y"])),
        "R": (int(cc["target"]["x"]), int(cc["target"]["y"])),
    }
    A_int, B_int = int(params["curve_a"]), int(params["curve_b"])
    assignment = int(attempt["assignment"])
    tx = pts["R"][0]
    f_poly = {12: 1, 3: 1, 0: 1}
    A, B = iota(A_int), iota(B_int)

    inverses = {x: gf_inv(x, modulus_int) if x else 0 for x, _ in pts.values()}
    values = sorted({A_int, B_int, u1, x1, x2, x3} | {c for p in pts.values() for c in p}
                    | set(inverses.values()))
    out: list[str] = []
    w = out.append
    w("/-")
    w("AUTO-GENERATED by scripts/export_lean_cert.py from " + str(source.relative_to(ROOT) if source.is_relative_to(ROOT) else source))
    w("Do not edit by hand; re-run the exporter.")
    w(f"seed={params['seed']}  attempt={attempt['attempt']}  assignment={assignment}")
    w(f"decoded u1={u1} x1={x1} x2={x2} x3={x3}  target R=({tx}, {pts['R'][1]})")
    w("-/")
    w("import Semaev.CertBase")
    w("")
    w("set_option linter.unusedSectionVars false")
    w("set_option maxHeartbeats 1000000")
    w("")
    w("noncomputable section")
    w("")
    w("namespace Semaev.Cert.Note7")
    w("")
    w("open Semaev Semaev.Cert WeierstrassCurve.Affine")
    w("")
    w("/-! ## Layer 1: kernel computation on the exported integers -/")
    w("")
    w("/-- Both chained S₃ equations vanish and all five points lie on the curve, computed in")
    w("`F₂[α]/(α¹² + α³ + 1)` by the Lean kernel. -/")
    checks = [f"s3 {B_int} {u1} {x1} {x2} = 0", f"s3 {B_int} {u1} {x3} {tx} = 0"]
    checks += [f"onCurve {A_int} {B_int} {x} {y} = true" for x, y in pts.values()]
    w("theorem computed :\n    " + " ∧\n    ".join(checks) + " := by\n  decide +kernel")
    w("")
    w("/-- The 24-bit SAT assignment decodes (Python layout) to the exported `u₁, x₁, x₂, x₃`. -/")
    w("theorem assignment_bits :")
    w(f"    (∀ j : Fin 12, Nat.testBit {assignment} j = Nat.testBit {u1} j) ∧")
    for off, xv in ((12, x1), (16, x2), (20, x3)):
        sep = " ∧" if off != 20 else " := by"
        w(f"    (∀ j : Fin 12, ((j : ℕ) < 4 && Nat.testBit {assignment} ({off} + j)) = Nat.testBit {xv} j){sep}")
    w("  decide +kernel")
    w("")
    w("/-! ## Layer 2: every characteristic-2 field with a root of `α¹² + α³ + 1` -/")
    w("")
    w("variable {K : Type*} [Field K] [CharP K 2] [DecidableEq K] (α : K)")
    w("")
    for v in values:
        w(f"lemma ι_{v} : ι α {v} = {lean_iota_rhs(v)} := by")
        w("  simp (config := {decide := true}) [ι, Fin.sum_univ_succ]")
        w("  try ring")
        w("")
    w("variable (hα : α ^ 12 + α ^ 3 + 1 = 0)")
    w("include hα")
    w("")

    def rw_list(vs: list[int]) -> str:
        return ", ".join(f"ι_{v}" for v in dict.fromkeys(vs))

    # S3 identities in the Python orientation S3(u1, x1, x2), S3(u1, x3, z).
    for name, args in (("first", (u1, x1, x2)), ("second", (u1, x3, tx))):
        q, r = certificate(s3_poly(B, *(iota(a) for a in args)), f_poly)
        w(f"lemma s3_{name} : S3 (ι α {B_int}) (ι α {args[0]}) (ι α {args[1]}) (ι α {args[2]}) = 0 := by")
        w(f"  rw [{rw_list([B_int, *args])}]")
        w("  unfold S3")
        w(f"  linear_combination ({lean_poly(q)}) * hα + ({lean_poly(r)}) * two_eq_zero' (K := K)")
        w("")
    for name, (x, y) in pts.items():
        q, r = certificate(curve_poly(A, B, iota(x), iota(y)), f_poly)
        w(f"lemma eq_{name} : (E (ι α {A_int}) (ι α {B_int})).Equation (ι α {x}) (ι α {y}) := by")
        w(f"  rw [equation_E_iff, {rw_list([A_int, B_int, x, y])}]")
        w(f"  linear_combination ({lean_poly(q)}) * hα + ({lean_poly(r)}) * two_eq_zero' (K := K)")
        w("")
        inv = inverses[x]
        q, r = certificate(p_add(p_mul(iota(x), iota(inv)), p_const(-1)), f_poly)
        w(f"lemma ne_{name} : ι α {x} ≠ 0 := by")
        w(f"  have h : ι α {x} * ι α {inv} = 1 := by")
        w(f"    rw [{rw_list([x, inv])}]")
        w(f"    linear_combination ({lean_poly(q)}) * hα + ({lean_poly(r)}) * two_eq_zero' (K := K)")
        w("  intro h0; rw [h0, zero_mul] at h; exact zero_ne_one h")
        w("")
        w(f"/-- The exported point `{name} = ({x}, {y})` as a point of Mathlib's `W.Point`. -/")
        w(f"def {name} : (E (ι α {A_int}) (ι α {B_int})).Point :=")
        w(f"  .some _ _ (nonsingular_of_equation (eq_{name} α hα) (ne_{name} α hα))")
        w("")
    w("/-- **Certified relation, first link** (Theorem 1 applied to the certificate):")
    w("`P₁ ± P₂ ± U = 0`. -/")
    w("theorem relation_first :")
    w("    ∃ s₂ s₃ : Bool, P1 α hα + sgn s₂ (P2 α hα) + sgn s₃ (U α hα) = 0 := by")
    w("  refine (S3_iff _ _ _).mp ?_")
    w("  have h := s3_first α hα")
    w("  rwa [(S3_symmetric _ _ _ _).2.2.1] at h")
    w("")
    w("/-- **Certified relation, second link**: `U ± P₃ ± R = 0`, so `R = ±P₁ ± P₂ ± P₃`. -/")
    w("theorem relation_second :")
    w("    ∃ s₂ s₃ : Bool, U α hα + sgn s₂ (P3 α hα) + sgn s₃ (R α hα) = 0 :=")
    w("  (S3_iff _ _ _).mp (s3_second α hα)")
    w("")
    w("/-- **Theorem 2 applied to the certificate**: with the polynomial basis `b j = αʲ`, the")
    w(f"SAT assignment `{assignment}` satisfies all 24 coordinate equations of the note-#7 system. -/")
    w("theorem assignment_solves [Module (ZMod 2) K] (b : Module.Basis (Fin 12) (ZMod 2) K)")
    w("    (hb : ∀ j, b j = α ^ (j : ℕ)) :")
    w(f"    Solves b (ι α {B_int}) (ι α {tx}) (note7Assignment {assignment}) := by")
    w("  obtain ⟨h0, h1, h2, h3⟩ := assignment_bits")
    w(f"  rw [solves_iff, decodeFull_note7 α b hb {assignment} {u1} h0,")
    w(f"    decodeV_note7 α b hb {assignment} 12 {x1} (note7Assignment {assignment}).x₁ (fun _ => rfl) h1,")
    w(f"    decodeV_note7 α b hb {assignment} 16 {x2} (note7Assignment {assignment}).x₂ (fun _ => rfl) h2,")
    w(f"    decodeV_note7 α b hb {assignment} 20 {x3} (note7Assignment {assignment}).x₃ (fun _ => rfl) h3]")
    w("  exact ⟨s3_first α hα, s3_second α hα⟩")
    w("")
    w("end Semaev.Cert.Note7")
    w("")
    w("end")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(out) + "\n")
    print(f"wrote {target} ({len(out)} lines)")


if __name__ == "__main__":
    main()
