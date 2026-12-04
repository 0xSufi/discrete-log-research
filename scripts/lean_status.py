#!/usr/bin/env python3
"""Build data/lean-status.json for the web UI: theorem list, paper references, live axiom check."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
THEOREMS = [
    ("Semaev.S3_iff", "S₃ correctness", "S₃(x₁,x₂,x₃) = 0 iff ±P₁ ± P₂ ± P₃ = 0 on Y² + XY = X³ + AX² + B (char 2)", "§2, eq. (13)", "proved"),
    ("Semaev.S3_symmetric", "S₃ symmetry", "S₃ is invariant under every permutation of its arguments", "§2", "proved"),
    ("Semaev.S3_frobenius_iff", "Frobenius equivariance", "S₃(B², x₁², x₂², x₃²) = S₃(B, x₁, x₂, x₃)²; generalises discovered conjecture #14", "not in the paper", "proved"),
    ("Semaev.weil_descent", "Weil descent", "A Boolean assignment solves the chained system iff the decoded (u₁, x₁, x₂, x₃) satisfy both S₃ equations with xᵢ ∈ V (unique)", "§3, eqs. (4), (6)", "proved"),
    ("Semaev.note7_descent", "Weil descent, n=12 k=4 t=3", "The note-7 instance with the dlog_algebra bit layout", "§3", "proved"),
    ("Semaev.chain_solves_iff", "Chained descent, any t", "Generic chain of length t, any n, k", "eq. (4)", "proved"),
    ("Semaev.index_calculus_sound", "Index-calculus soundness", "Valid relations + kernel vector with Σλb ≠ 0 give x with x·P = Q", "§1", "proved"),
    ("Semaev.kernel_exists", "Kernel existence", "More relations than factor-base elements give a nonzero kernel vector", "§1", "proved"),
    ("Semaev.Complexity.subexp_conditional", "Sub-exponential bound (conditional)", "Under FirstFallDegreeHyp and RandomMappingHyp: cost ≤ 6n¹⁹·2^{c√(n ln n)}, c = √(2/ln 2)", "§4.3–4.5, eqs. (10), (12), (14), (15)", "conditional"),
    ("Semaev.Complexity.subexp_asymptotic", "Sub-exponential bound, asymptotic (conditional)", "Under the same hypotheses: cost ≤ 2^{(c+ε)√(n ln n)} eventually", "abstract, §4.5.2", "conditional"),
    ("Semaev.Cert.Note7.relation_first", "Certificate: first relation", "Exported note-7 solution gives P₁ ± P₂ ± U = 0", "lean/certificates/note7-result.json", "certificate"),
    ("Semaev.Cert.Note7.relation_second", "Certificate: second relation", "U ± P₃ ± R = 0", "lean/certificates/note7-result.json", "certificate"),
    ("Semaev.Cert.Note7.assignment_solves", "Certificate: assignment", "The SAT assignment solves all 24 coordinate equations", "lean/certificates/note7-result.json", "certificate"),
]
HYPOTHESES = [
    ("FirstFallDegreeHyp", "Assumption 1 (§4.5): d_F4 ≤ 4 for 2 ≤ m < n", "heuristic, disputed"),
    ("RandomMappingHyp", "Eq. (10): decomposition probability ≈ 2^{mk−n}/m!", "heuristic"),
]


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "lean-status.json"
    check = ROOT / "lean" / ".lake" / "status_check.lean"
    check.write_text("import Semaev.S3\nimport Semaev.Descent\nimport Semaev.IndexCalculus\nimport Semaev.Hypothesis\nimport Semaev.Certificates\n" + "".join(f"#print axioms {name}\n" for name, *_ in THEOREMS))
    env = {**os.environ, "PATH": f"{Path.home() / '.elan' / 'bin'}:{os.environ.get('PATH', '')}"}
    build = subprocess.run(["lake", "build"], cwd=ROOT / "lean", capture_output=True, text=True, env=env)
    run = subprocess.run(["lake", "env", "lean", str(check)], cwd=ROOT / "lean", capture_output=True, text=True, env=env)
    check.unlink(missing_ok=True)
    # independent replay of every Semaev declaration through leanchecker (outside the compiler)
    built = ROOT / "lean" / ".lake" / "build" / "lib" / "lean"
    modules = sorted(str(p.relative_to(built).with_suffix("")).replace("/", ".") for p in built.glob("Semaev/**/*.olean"))
    started = time.monotonic()
    replay = subprocess.run(["nice", "-n", "15", "lake", "env", "leanchecker", *modules], cwd=ROOT / "lean",
                            capture_output=True, text=True, env=env) if build.returncode == 0 and modules else None
    axioms = {m.group(1): [a.strip() for a in m.group(2).split(",")]
              for m in re.finditer(r"'([^']+)' depends on axioms: \[([^\]]*)\]", run.stdout)}
    grep = subprocess.run(["grep", "-rln", "--exclude-dir=.lake", r"sorry\|admit\|^axiom", "lean/"],
                          cwd=ROOT, capture_output=True, text=True)
    status = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "build_ok": build.returncode == 0,
        "build_tail": (build.stdout + build.stderr).strip().splitlines()[-1:] or [],
        "forbidden_words_clean": grep.stdout.strip() == "",
        "replay": {"tool": "leanchecker", "ok": bool(replay and replay.returncode == 0), "modules": modules,
                   "seconds": round(time.monotonic() - started, 1),
                   "tail": ((replay.stdout + replay.stderr).strip().splitlines()[-3:] if replay else ["build failed: not replayed"])},
        "paper": "I. Semaev, New algorithm for the discrete logarithm problem on elliptic curves, arXiv:1504.01175v1",
        "theorems": [{"name": n, "title": t, "statement": s, "reference": r, "kind": k, "axioms": axioms.get(n)}
                     for n, t, s, r, k in THEOREMS],
        "hypotheses": [{"name": n, "statement": s, "status": st} for n, s, st in HYPOTHESES],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(status, indent=1, ensure_ascii=False))
    print(f"wrote {out}: build_ok={status['build_ok']} replay_ok={status['replay']['ok']} theorems_with_axioms={len(axioms)}")


if __name__ == "__main__":
    main()
