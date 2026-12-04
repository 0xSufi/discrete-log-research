"""Generate Lean statements for surviving conjectures and check proofs with Lake."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import threading
import subprocess
import tempfile
from pathlib import Path

from .falsify import instances
from .quantities import LEAN_MAX_N, LEAN_QUANTITY
from .field import MODULI
from .quantities import lean_fb, lean_int_expr, resolve_k

def _find_lean_dir() -> Path:
    """DLOG_LEAN_DIR, else the `lean/` project of the source checkout this package lives in."""
    if os.getenv("DLOG_LEAN_DIR"):
        return Path(os.environ["DLOG_LEAN_DIR"])
    for parent in Path(__file__).resolve().parents:
        if (parent / "lean" / "lakefile.lean").exists():
            return parent / "lean"
    return Path.cwd() / "lean"


LEAN_DIR = _find_lean_dir()
LEAN_REL = {"==": "=", "<=": "≤", ">=": "≥", "<": "<", ">": ">"}
FORBIDDEN = re.compile(r"\b(sorry|admit|axiom|native_decide_unsafe|implemented_by|extern|unsafe|opaque|macro|elab|syntax|open\s+private|set_option\s+debug|#exit|run_cmd|run_tac)\b")


def lean_supported(conj: dict) -> bool:
    if conj.get("field", "F2n") == "Fp":
        return conj["quantity"] in FP_LEAN_MAX_N
    return conj["quantity"] in LEAN_QUANTITY


# Lean-evaluable instance caps for the prime-field quantities (n ≤ 12 keeps `decide` feasible)
FP_LEAN_MAX_N = {"fb_size": 16, "decomp2_count": 12}
FP_LEAN_QUANTITY = {"fb_size": "fpFbSizeK", "decomp2_count": "fpDecomp2Count"}


def lean_instances(conj: dict) -> list[tuple[int, dict, dict | None]]:
    if conj.get("field", "F2n") == "Fp":
        limit = FP_LEAN_MAX_N[conj["quantity"]]
    else:
        limit = LEAN_MAX_N[conj["quantity"]]
    return [inst for inst in instances(conj) if inst[0] <= limit]


def statement(conj: dict) -> str | None:
    """The Lean proposition: conjunction over all Lean-evaluable instances (n ≤ LEAN_MAX_N)."""
    if not lean_supported(conj):
        return None
    insts = lean_instances(conj)
    if not insts:
        return None
    rel = LEAN_REL[conj["relation"]]
    if conj.get("field", "F2n") == "Fp":
        return _statement_fp(conj, insts, rel)
    fn = LEAN_QUANTITY[conj["quantity"]]
    parts = []
    for n, fb, rhs_fb in insts:
        f = MODULI[n]
        lhs = f"(({fn} {n} {f} {conj['B']} {lean_fb(fb, n)} : ℕ) : ℤ)"
        if rhs_fb is None:
            rhs = lean_int_expr(conj["rhs"]["expr"], {"n": n, "k": resolve_k(fb, n)})
        else:
            rhs = f"(({fn} {n} {f} {conj['B']} {lean_fb(rhs_fb, n)} : ℕ) : ℤ)"
        parts.append(f"{lhs} {rel} {rhs}")
    return " ∧\n    ".join(parts)


def _statement_fp(conj: dict, insts: list, rel: str) -> str:
    """Instances against the core-only Semaev.FiniteP definitions (p is the least prime >= 2^n)."""
    from .primefield import smallest_prime_at_least

    quantity = conj["quantity"]
    parts = []
    for n, fb, rhs_fb in insts:
        k = resolve_k(fb, n)
        if quantity == "fb_size":
            lhs = f"((fpFbSize {k} : Nat) : Int)"
        else:
            lhs = f"((fpDecomp2Count {smallest_prime_at_least(n)} (intervalFB {k}) : Nat) : Int)"
        if rhs_fb is None:
            rhs = lean_int_expr(conj["rhs"]["expr"], {"n": n, "k": k}, int_notation="Int")
        elif quantity == "fb_size":
            rhs = f"((fpFbSize {resolve_k(rhs_fb, n)} : Nat) : Int)"
        else:
            rhs = f"((fpDecomp2Count {smallest_prime_at_least(n)} (intervalFB {resolve_k(rhs_fb, n)}) : Nat) : Int)"
        parts.append(f"{lhs} {rel} {rhs}")
    return " ∧\n    ".join(parts)


def theorem_name(conj: dict) -> str:
    digest = hashlib.sha256(repr(sorted(conj.items())).encode()).hexdigest()[:10]
    return f"conj_{digest}"


def general_name(conj: dict) -> str:
    digest = hashlib.sha256(("general:" + repr(sorted(conj.items()))).encode()).hexdigest()[:10]
    return f"conjgen_{digest}"


def _k_term(k: object) -> str | None:
    """A Lean Nat term for a factor-base dimension (int or an expression in n)."""
    if isinstance(k, int):
        return str(k)
    try:
        expr = lean_int_expr(str(k), {"n": "(n : ℤ)"})
    except (ValueError, KeyError, SyntaxError):
        return None
    return f"({expr}).toNat"


def _parametric_fb(fb: dict, field: str) -> str | None:
    """A Lean FB term computed from n, for the binary factor-base kinds that admit one."""
    if field == "Fp":
        return None  # Fp sides are rendered directly from the k term in general_statement
    k = _k_term(fb.get("k", "ceil(n/2)"))
    if k is None:
        return None
    kind = fb["kind"]
    if kind == "lowdeg":
        return f"(lowdegFB {k})"
    if kind == "shifted":
        return f"(shiftedFB {int(fb.get('shift', 1))} {k})"
    if kind == "frobenius":
        return f"(frobeniusFB n (modulusOf n) {k} {int(fb.get('power', 1))})"
    if kind == "power_image":
        return f"(FB.powImage {k} {int(fb.get('exponent', 3))})"
    return None  # 'random' bases are defined by Python's RNG and have no parametric form


def _shifted_ok(conj: dict) -> bool:
    """Shifted bases need s + k - 1 < n at every n in the range (masks must be < 2^n)."""
    lo, hi = conj["n_range"]
    for fb in (conj["factor_base"], conj["rhs"].get("factor_base")):
        if fb and fb["kind"] == "shifted":
            s = int(fb.get("shift", 1))
            for n in range(lo, hi + 1):
                try:
                    if s + resolve_k(fb, n) > n:
                        return False
                except ValueError:
                    return False
    return True


def general_statement(conj: dict) -> str | None:
    """The conjecture as ONE universally quantified Lean statement over its full n range,
    with the modulus/prime and factor base computed from n (modulusOf/primeOf/parametric
    factor bases).  None when the spec has no parametric form."""
    if not lean_supported(conj) or not _shifted_ok(conj):
        return None
    lo, hi = conj["n_range"]
    field = conj.get("field", "F2n")
    rel = LEAN_REL[conj["relation"]]
    quantity = conj["quantity"]

    def side(fb: dict) -> str | None:
        k = _k_term(fb.get("k", "ceil(n/2)"))
        if k is None:
            return None
        if field == "Fp":
            if quantity == "fb_size":
                return f"((fpFbSize {k} : Nat) : ℤ)"
            return f"((fpDecomp2Count (primeOf n) (intervalFB {k}) : Nat) : ℤ)"
        fb_term = _parametric_fb(fb, field)
        if fb_term is None:
            return None
        return f"(({LEAN_QUANTITY[quantity]} n (modulusOf n) {conj['B']} {fb_term} : Nat) : ℤ)"

    lhs = side(conj["factor_base"])
    if lhs is None:
        return None
    rhs_fb = conj["rhs"].get("factor_base")
    if rhs_fb is not None:
        rhs = side(rhs_fb)
        if rhs is None:
            return None
    else:
        try:
            # k in the rhs is the first factor base's dimension, as a Nat term coerced to ℤ
            k_expr = _k_term(conj["factor_base"].get("k", "ceil(n/2)"))
            rhs = lean_int_expr(conj["rhs"]["expr"], {"n": "(n : ℤ)", "k": f"(({k_expr}) : ℤ)"})
        except (ValueError, KeyError, SyntaxError):
            return None
    return f"∀ n : Nat, {lo} ≤ n → n ≤ {hi} →\n    {lhs} {rel} {rhs}"


def render_general(conj: dict, proof: str) -> str | None:
    """A lake-checkable file proving the general (∀ n) form; the statement is rendered here,
    never taken from the worker."""
    stmt = general_statement(conj)
    if stmt is None:
        return None
    name = general_name(conj)
    lo, hi = conj["n_range"]
    comment = (conj["title"] + "\n\n" + conj["statement"]).replace("-/", "- /")
    if conj.get("field", "F2n") == "Fp":
        header = "import Semaev.FiniteP\nimport Mathlib.Tactic.IntervalCases\n\nopen Semaev.FiniteP\n\n"
        setting = "F_p with p the least prime >= 2^n (primeOf), curve y^2 = x^3 + x + 1"
    else:
        header = "import Semaev.Finite\nimport Mathlib.Tactic.IntervalCases\n\nopen Semaev.Finite\n\n"
        setting = f"B = {conj['B']}"
    return (
        header +
        f"/-- {comment}\n\nGeneral (universally quantified) form over the full range "
        f"[{lo}, {hi}] ({setting}). -/\n"
        f"theorem {name} :\n    {stmt} := by\n  {proof.strip()}\n\n"
        f"#print axioms {name}\n"
    )


def render(conj: dict, proof: str) -> str:
    name = theorem_name(conj)
    lo, hi = conj["n_range"]
    insts = lean_instances(conj)
    covered = sorted({n for n, _, _ in insts})
    comment = (conj["title"] + "\n\n" + conj["statement"]).replace("-/", "- /")
    if conj.get("field", "F2n") == "Fp":
        header = "import Semaev.FiniteP\n\nopen Semaev.FiniteP\n\n"
        setting = f"F_p with p the least prime >= 2^n, curve y^2 = x^3 + x + 1"
    else:
        header = "import Semaev.Finite\n\nopen Semaev.Finite\n\n"
        setting = f"B = {conj['B']}"
    return (
        header +
        f"/-- {comment}\n\nMachine statement: instances n ∈ {covered} of the conjecture's range "
        f"[{lo}, {hi}] ({setting}). -/\n"
        f"theorem {name} :\n    {statement(conj)} := by\n  {proof.strip()}\n\n"
        f"#print axioms {name}\n"
    )


# Proofs come from untrusted workers and are compiled on the coordinator, so they are checked
# against an allowlist (a blocklist cannot stop `#eval IO.Process.run …` on a new line). Conjecture
# statements are finite evaluations, so structural tactics plus decision procedures suffice.
# No identifiers, strings, `#` commands or attributes can appear.
PROOF_TOKEN = re.compile(
    r"\s+|refine|constructor|and_intros|exact|rfl|decide|native_decide|norm_num|simp_arith|simp|omega|"
    r"first|all_goals|any_goals|repeat|\+kernel|set_option|maxHeartbeats|maxRecDepth|in(?![\w])|\d{1,8}|"
    r"intro|intros|interval_cases|rename_i|case(?![\w])|"
    # bound-variable names for intro/interval_cases: n, k, h, h1, h2, hn, hl, hh, ...
    r"[nhk][a-z]?[0-9]?(?![\w])|"
    r"\?_|⟨|⟩|,|<;>|·|\||\(|\)")


def proof_is_admissible(proof: str) -> str | None:
    if len(proof) > 2000:
        return "proof too long"
    if FORBIDDEN.search(proof):
        return "proof uses a forbidden keyword"
    position = 0
    while position < len(proof):
        match = PROOF_TOKEN.match(proof, position)
        if not match or match.end() == position:
            return f"proof uses something outside the allowed tactics near {proof[position:position + 20]!r}"
        position = match.end()
    lines = proof.strip().splitlines()
    if any(line and not line[0].isspace() for line in lines[1:]):
        return "every line after the first must be indented"
    return None


_LEAN_SLOT = threading.BoundedSemaphore(int(os.getenv("DLOG_LEAN_CONCURRENCY", "1")))


def lake_check(text: str, timeout: float = 600) -> dict:
    """Compile a standalone file against the Semaev library; one Lean process at a time per process
    (a public coordinator must not be made to run dozens of Lean builds at once)."""
    with _LEAN_SLOT:
        return _lake_check(text, timeout)


def lean_available() -> bool:
    """True when `lake` is installed and the Semaev library in LEAN_DIR has been built."""
    lake = shutil.which("lake") or str(Path.home() / ".elan" / "bin" / "lake")
    return Path(lake).exists() and (LEAN_DIR / ".lake" / "build").is_dir()


def _lake_check(text: str, timeout: float = 600) -> dict:  # noqa: C901
    """Compile a standalone file against the Semaev library; reject any admitted goal."""
    if not lean_available():
        return {"ok": False, "axioms": [], "output": f"Lean project not built at {LEAN_DIR}"}
    # Compile to a module file, then replay that module through `leanchecker`, an independent
    # re-check of every declaration by Lean's kernel outside the compiler that produced it.
    # A proof counts only if both pass.
    workdir = Path(tempfile.mkdtemp(prefix="check-", dir=LEAN_DIR / ".lake"))
    path, olean = workdir / "DlogCheck.lean", workdir / "DlogCheck.olean"
    path.write_text(text)
    env = {**os.environ, "PATH": f"{Path.home() / '.elan' / 'bin'}:{os.environ.get('PATH', '')}"}
    try:
        process = subprocess.run(["nice", "-n", "10", "lake", "env", "lean", f"--root={workdir}", "-o", str(olean), str(path)],
                                 cwd=LEAN_DIR, capture_output=True, text=True, timeout=timeout, env=env)
        output = (process.stdout + process.stderr)[-6000:]
        found = re.findall(r"depends on axioms: \[([^\]]*)\]", output)
        axioms = [a.strip() for a in found[0].split(",")] if found else []
        bad = [a for a in axioms if a not in STANDARD_AXIOMS and not NATIVE_AXIOM.search(a)]
        ok = (process.returncode == 0 and bool(found) and not bad and "sorry" not in output
              and ": error" not in output)
        replay = replay_check(workdir, "DlogCheck", env) if ok else None
        if replay is not None and not replay["ok"]:
            ok = False
            output += "\nleanchecker replay failed: " + replay["output"][-1500:]
        return {"ok": ok, "returncode": process.returncode, "output": output, "axioms": axioms,
                "uses_native": any(NATIVE_AXIOM.search(a) for a in axioms), "rejected_axioms": bad,
                "replayed": bool(replay and replay["ok"])}
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": None, "output": f"lake check exceeded {timeout:g}s", "axioms": []}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def replay_check(workdir: Path, module: str, env: dict, timeout: float = 600) -> dict:
    """Run `leanchecker` on a compiled module found in ``workdir`` (its imports come from the built
    library). Returns {"ok", "output"}; a missing leanchecker counts as a failure, never a pass."""
    try:
        lean_path = subprocess.run(["lake", "env", "printenv", "LEAN_PATH"], cwd=LEAN_DIR, capture_output=True,
                                   text=True, timeout=120, env=env).stdout.strip()
        process = subprocess.run(["nice", "-n", "10", "lake", "env", "leanchecker", module], cwd=LEAN_DIR,
                                 capture_output=True, text=True, timeout=timeout,
                                 env={**env, "LEAN_PATH": f"{workdir}:{lean_path}"})
        return {"ok": process.returncode == 0, "output": (process.stdout + process.stderr)[-3000:]}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"ok": False, "output": f"leanchecker did not run: {error}"}


STANDARD_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
# `native_decide` (Lean ≥ 4.2x) records the compiled evaluation as a per-theorem auxiliary axiom
# `<thm>._native.native_decide.ax_*` (it plays the role of `Lean.ofReduceBool`): trusted compiler.
NATIVE_AXIOM = re.compile(r"\._native\.native_decide\.ax_\d+(_\d+)*$")
# (tactic, timeout seconds): kernel-checked evaluation first, compiled evaluation second
PORTFOLIO = (("decide +kernel", 90), ("native_decide", 600))
